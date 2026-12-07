import io
import logging
import os
import time
from pathlib import Path
import numpy as np
from PIL import Image
import onnxruntime as ort

logger = logging.getLogger("uvicorn.error")


class VisualClassifier:
    """Singleton ONNX inference engine using CPUExecutionProvider."""
    
    _instance: "VisualClassifier | None" = None

    def __init__(self, model_path: str = "models/nsfw_classifier_5class_quantized.onnx"):
        self.model_path = Path(model_path)
        if not self.model_path.exists():
            fallback = Path("models/nsfw_model_quantized.onnx")
            if fallback.exists():
                self.model_path = fallback
            else:
                self.model_path = Path("models/baseline_classifier.onnx")

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 4
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        
        self.session = ort.InferenceSession(
            str(self.model_path),
            sess_options=opts,
            providers=["CPUExecutionProvider"]
        )
        self.input_name = self.session.get_inputs()[0].name
        self.output_name = self.session.get_outputs()[0].name
        self.is_vit_nsfw = "pixel_values" in self.input_name

    @classmethod
    def get_instance(cls, model_path: str = "models/nsfw_classifier_5class_quantized.onnx") -> "VisualClassifier":
        if cls._instance is None:
            cls._instance = cls(model_path)
        return cls._instance

    def preprocess(self, image_bytes: bytes) -> np.ndarray:
        """Decodes image bytes, resizes to 224x224 RGB, normalizes to NCHW float32."""
        image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        return self._preprocess_image(image)

    def _preprocess_image(self, image: Image.Image) -> np.ndarray:
        image = image.resize((224, 224), Image.Resampling.BILINEAR)
        arr = np.array(image, dtype=np.float32) / 255.0  # [224, 224, 3]
        
        if self.is_vit_nsfw:
            # ViT preprocessor uses mean=0.5, std=0.5
            mean = np.array([0.5, 0.5, 0.5], dtype=np.float32)
            std = np.array([0.5, 0.5, 0.5], dtype=np.float32)
        else:
            # Standard ImageNet mean and std
            mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
            std = np.array([0.229, 0.224, 0.225], dtype=np.float32)

        arr = (arr - mean) / std

        # Transpose HWC -> CHW, add batch dimension -> NCHW [1, 3, 224, 224]
        arr = np.transpose(arr, (2, 0, 1))
        arr = np.expand_dims(arr, axis=0)
        return arr

    def infer(self, image_bytes: bytes) -> tuple[float, float]:
        """Runs inference. Returns (risk_confidence: float [0..1], latency_ms: float)."""
        t0 = time.perf_counter()
        with Image.open(io.BytesIO(image_bytes)) as source:
            image = source.convert("RGB")
        scores = {"full": self._infer_image(image)}
        # Bounded experiment: three overlapping square crops on portrait screens.
        if os.getenv("JEDA_VISUAL_REGIONS", "1") == "1":
            width, height = image.size
            if height >= 1.5 * width and width >= 224:
                for name, y in (("upper", 0), ("middle", (height-width)//2), ("lower", height-width)):
                    scores[name] = self._infer_image(image.crop((0, y, width, y+width)))
        confidence = max(scores.values())
        latency_ms = (time.perf_counter() - t0) * 1000.0
        logger.info("JEDA_VISUAL %s selected=%.4f latency_ms=%.1f",
                    " ".join(f"{name}={score:.4f}" for name, score in scores.items()),
                    confidence, latency_ms)
        return confidence, latency_ms

    def _infer_image(self, image: Image.Image) -> float:
        tensor = self._preprocess_image(image)
        outputs = self.session.run([self.output_name], {self.input_name: tensor})

        raw_out = outputs[0][0]
        if len(raw_out) == 5:
            # 5-class model: 0: drawings, 1: hentai, 2: neutral, 3: porn, 4: sexy
            exp_logits = np.exp(raw_out - np.max(raw_out))
            probs = exp_logits / np.sum(exp_logits)
            # Explicit/adult score = sum of hentai + porn + sexy
            risk_confidence = float(probs[1] + probs[3] + probs[4])
        elif self.is_vit_nsfw:
            # 2-class ViT model: 0: normal, 1: nsfw
            exp_logits = np.exp(raw_out - np.max(raw_out))
            probs = exp_logits / np.sum(exp_logits)
            risk_confidence = float(probs[1])
        else:
            probs = raw_out
            risk_confidence = float(probs[1]) if len(probs) > 1 else float(probs[0])

        if not np.isfinite(risk_confidence) or not 0.0 <= risk_confidence <= 1.000001:
            raise ValueError("Invalid classifier confidence")
        return min(risk_confidence, 1.0)
