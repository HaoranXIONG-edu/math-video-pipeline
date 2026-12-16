"""Render logical lesson coordinates at native pixel density, including text and formulas."""
from types import SimpleNamespace
from PIL import Image, ImageDraw


class ScaledDraw:
    def __init__(self, image, scale):
        self.draw = ImageDraw.Draw(image)
        self.scale = scale

    def coords(self, value):
        if isinstance(value, (tuple, list)):
            return tuple(self.coords(v) for v in value)
        return value * self.scale

    def __getattr__(self, name):
        def paint(coords, *args, **kwargs):
            for key in ('width', 'radius'):
                if key in kwargs:
                    kwargs[key] = round(kwargs[key] * self.scale)
            return getattr(self.draw, name)(self.coords(coords), *args, **kwargs)
        return paint


def render_text_frame(pipeline, lesson, segment, scale=2, painter=None):
    """Keep layout measurements logical while drawing every glyph at output resolution."""
    if 'text' not in lesson['question']:
        raise ValueError('HD rendering requires a checked native text question')
    output_scale = scale
    scale *= 2
    original_image, original_draw, original_text = pipeline.Image, pipeline.ImageDraw, pipeline.text

    def text(draw, x, y, value, size=24, color=pipeline.INK, maxw=None, lineheight=34, **kwargs):
        if isinstance(draw, ScaledDraw):
            lines, boxes = original_text(draw.draw, x*scale, y*scale, value, round(size*scale), color,
                                         maxw*scale if maxw else None, lineheight*scale, **kwargs)
            return lines, [tuple(v/scale for v in box) for box in boxes]
        return original_text(draw, x, y, value, size, color, maxw, lineheight, **kwargs)

    pipeline.Image = SimpleNamespace(new=lambda mode, size, color=0: Image.new(mode, tuple(round(v*scale) for v in size), color))
    pipeline.ImageDraw = SimpleNamespace(Draw=lambda im: ScaledDraw(im, scale))
    pipeline.text = text
    try:
        image = (painter or pipeline.frame)(lesson, segment)
        return image.resize((1280*output_scale, 720*output_scale), Image.Resampling.LANCZOS)
    finally:
        pipeline.Image, pipeline.ImageDraw, pipeline.text = original_image, original_draw, original_text
