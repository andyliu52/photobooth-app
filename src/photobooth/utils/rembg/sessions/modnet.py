from collections.abc import Sequence

import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image
from PIL.Image import Image as PILImage

from .base import BaseSession
from .u2netp import U2netpSession


def fill_missing_parts(mask: PILImage, second_mask: PILImage) -> PILImage:
    """
    Add the parts to the mask that the second mask is sure about.
    Only the inside of these parts is used, so the fine edges of the first mask are kept.
    """
    # A quarter of the size is enough for the inside of an area.
    size = (max(1, mask.width // 4), max(1, mask.height // 4))
    solid = (cv2.resize(np.asarray(second_mask), size, interpolation=cv2.INTER_AREA) > 230).astype(np.uint8) * 255
    margin = max(3, max(mask.size) // 150) | 1
    # The blur reaches as far as the erosion took away, so nothing is added outside of the solid area.
    # People are often cut off by the edge of the photo, which is not an edge of the person. Erode ignores the outside by default.
    inside = cv2.GaussianBlur(cv2.erode(solid, np.ones((margin, margin), np.uint8)), (margin, margin), 0)
    inside = cv2.resize(inside, mask.size, interpolation=cv2.INTER_LINEAR)

    return Image.fromarray(np.maximum(np.asarray(mask), inside))


class ModnetSession(BaseSession):
    def __init__(self, model_name: str, sess_opts: ort.SessionOptions, *args, **kwargs):
        super().__init__(model_name, sess_opts, *args, **kwargs)
        # Modnet has the better edges but sometimes misses dark clothes. The small u2netp finds most of these.
        self.second_session = U2netpSession(U2netpSession.name(), sess_opts)

    def predict(self, img: PILImage, *args, **kwargs) -> PILImage:
        """
        Predicts the output masks for the input image using the inner session.

        Parameters:
            img (PILImage): The input image.

        Returns:
            List[PILImage]: The list of output masks.
        """

        resize_to = self.get_ref_size(img.width, img.height, 512)

        ort_outs = self.inner_session.run(None, self.normalize_2(img, resize_to))
        assert isinstance(ort_outs, Sequence)
        assert isinstance(ort_outs[0], np.ndarray)

        pred: np.ndarray = ort_outs[0][:, 0, :, :]

        mask = Image.fromarray((np.squeeze(pred) * 255).astype("uint8"))

        mask = mask.resize(img.size, Image.Resampling.BICUBIC)

        return fill_missing_parts(mask, self.second_session.predict(img))

    @classmethod
    def download_models(cls):
        return cls.models_included_home() / f"{cls.name()}.onnx"

    @classmethod
    def name(cls):
        return "modnet"
