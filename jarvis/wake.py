"""openWakeWord 喚醒詞偵測：內建 hey_jarvis 模型，完全離線。"""

import numpy as np
from openwakeword.model import Model
from openwakeword.utils import download_models

from . import config


class WakeListener:
    def __init__(self):
        self.model = None
        self.key = config.WAKE_WORD_MODEL
        try:
            from .corp import apply_corp_tls

            apply_corp_tls()
            download_models(model_names=[config.WAKE_WORD_MODEL])  # 已下載則自動跳過
            self.model = Model(
                wakeword_models=[config.WAKE_WORD_MODEL],
                inference_framework="onnx",
            )
        except Exception as exc:
            print(f"[wake] openWakeWord 未就緒（仍可用粵語短語喚醒）：{exc}")

    def score(self, frame: np.ndarray) -> float:
        """frame: int16 (1280,) @16kHz。返回 0–1 置信度。"""
        if self.model is None:
            return 0.0
        prediction = self.model.predict(frame)
        return float(prediction.get(self.key, 0.0))

    def reset(self) -> None:
        if self.model is not None:
            self.model.reset()
