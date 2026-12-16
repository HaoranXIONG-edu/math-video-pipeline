"""Check native density, antialiasing, layout coordinates and auxiliary dashes."""
import unittest
from PIL import Image
import pipeline as p
from high_resolution import render_text_frame

class QualityTests(unittest.TestCase):
    def test_native_density_and_antialiasing(self):
        lesson={'question':{'text':'AB=AD'}}
        def painter(lesson,segment):
            im=p.Image.new('RGB',(1280,720),'white')
            p.ImageDraw.Draw(im).line(((10,10),(300,197)),fill='black',width=2)
            p.draw_text(im,40,240,'AB=AD, x=1/2',24)
            return im
        logical=painter(lesson,{})
        result=render_text_frame(p,lesson,{},painter=painter)
        self.assertEqual(result.size,(2560,1440))
        # Freshly rasterized diagonals contain intermediate coverage values.
        values=set(result.crop((15,15,610,405)).convert('L').get_flattened_data())
        self.assertTrue(any(0<v<255 for v in values))
        self.assertEqual(logical.size,(1280,720))
        self.assertIs(p.Image,Image)
    def test_dashes_have_real_gaps(self):
        im=Image.new('RGB',(100,100),'white')
        p.diagram(im,[dict(type='line',a=[.1,.5],b=[.9,.5],color='black',width=1,dash=[8,4])],0,viewport=(0,0,100,100))
        self.assertEqual(im.getpixel((14,50)),(0,0,0))
        self.assertEqual(im.getpixel((20,50)),(255,255,255))
        self.assertEqual(im.getpixel((24,50)),(0,0,0))
    def test_failed_painter_restores_renderer(self):
        image,draw,text=p.Image,p.ImageDraw,p.text
        def fail(*unused):raise ValueError('test')
        with self.assertRaises(ValueError):render_text_frame(p,{'question':{'text':'AB'}},{},painter=fail)
        self.assertEqual((p.Image,p.ImageDraw,p.text),(image,draw,text))

if __name__=='__main__':unittest.main(verbosity=2)
