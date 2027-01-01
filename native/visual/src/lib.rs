//! Bounded CPU raster module for an already validated, ordinary visual mesh.
//! No native EDA actions, no file mutation, no unsafe code.
#![forbid(unsafe_code)]
use std::fmt;
const MAX_DIM: usize = 896;
const MAX_FACES: usize = 40_000;
const MAX_WORK: u64 = 150_000_000;
pub const MAX_INPUT: usize = 16 + 100 * MAX_FACES;
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Error { Header, Size, Bounds, InvalidFace, WorkLimit, Order }
impl fmt::Display for Error { fn fmt(&self,f:&mut fmt::Formatter<'_>)->fmt::Result { write!(f,"BPR1/{self:?}") } }
impl std::error::Error for Error {}
#[derive(Debug, Clone, Copy)]
pub struct Face { pub vertices:[[f64;3];3], pub denominator:f64, pub bounds:[usize;4], pub color:[u8;4] }
#[derive(Debug)]
pub struct Frame { width:usize, height:usize, faces:Vec<Face> }
impl Frame {
    pub fn new(width:usize,height:usize,faces:Vec<Face>)->Result<Self,Error> {
        if width==0 || height==0 || width>MAX_DIM || height>MAX_DIM || faces.len()>MAX_FACES { return Err(Error::Bounds); }
        let mut work=0u64; let mut blended=false;
        for f in &faces {
            let [xmin,ymin,xmax,ymax]=f.bounds;
            if xmin>xmax || ymin>ymax || xmax>=width || ymax>=height { return Err(Error::Bounds); }
            if !f.denominator.is_finite() || f.denominator.abs()<1e-9 || f.vertices.iter().flatten().any(|x| !x.is_finite() || x.abs()>1e7) { return Err(Error::InvalidFace); }
            let [a,b,c]=f.vertices;
            let actual=(b[1]-c[1])*(a[0]-c[0])+(c[0]-b[0])*(a[1]-c[1]);
            if !actual.is_finite() || actual!=f.denominator { return Err(Error::InvalidFace); }
            if f.color[3]<255 { blended=true; } else if blended { return Err(Error::Order); }
            work=work.checked_add(((xmax-xmin+1)*(ymax-ymin+1)) as u64).ok_or(Error::WorkLimit)?;
            if work>MAX_WORK { return Err(Error::WorkLimit); }
        }
        Ok(Self{width,height,faces})
    }
    pub fn decode(bytes:&[u8])->Result<Self,Error> {
        if bytes.len()<16 || bytes.len()>MAX_INPUT || &bytes[..4]!=b"BPR1" { return Err(Error::Header); }
        let u32_at=|offset:usize| u32::from_le_bytes(bytes[offset..offset+4].try_into().expect("fixed checked header")) as usize;
        let (width,height,n)=(u32_at(4),u32_at(8),u32_at(12));
        if n>MAX_FACES || bytes.len()!=16+100*n { return Err(Error::Size); }
        let mut faces=Vec::with_capacity(n);
        for chunk in bytes[16..].chunks_exact(100) {
            let f64_at=|o:usize| f64::from_le_bytes(chunk[o..o+8].try_into().expect("fixed chunk"));
            let usize_at=|o:usize| u32::from_le_bytes(chunk[o..o+4].try_into().expect("fixed chunk")) as usize;
            let vertices=std::array::from_fn(|i|std::array::from_fn(|j|f64_at((i*3+j)*8)));
            let bounds=std::array::from_fn(|i|usize_at(80+i*4));
            let color=chunk[96..100].try_into().expect("fixed chunk");
            faces.push(Face{vertices,denominator:f64_at(72),bounds,color});
        }
        Self::new(width,height,faces)
    }
    pub fn render(&self)->Vec<u8> {
        let len=self.width*self.height;
        let mut pixels=vec![0u8;len*4];
        for px in pixels.chunks_exact_mut(4) { px.copy_from_slice(&[220,229,232,255]); }
        let mut depth=vec![f64::NEG_INFINITY;len];
        for f in &self.faces {
            let [a,b,c]=f.vertices; let [xmin,ymin,xmax,ymax]=f.bounds; let den=f.denominator;
            let alpha=f.color[3]; let blend=f64::from(alpha)/255.;
            for y in ymin..=ymax { let py=y as f64+0.5;
                for x in xmin..=xmax { let px=x as f64+0.5;
                    let u=((b[1]-c[1])*(px-c[0])+(c[0]-b[0])*(py-c[1]))/den;
                    let v=((c[1]-a[1])*(px-c[0])+(a[0]-c[0])*(py-c[1]))/den;
                    let w=1.-u-v;
                    if u< -1e-8 || v< -1e-8 || w< -1e-8 {continue;}
                    let z=u*a[2]+v*b[2]+w*c[2]; let i=y*self.width+x;
                    if z<depth[i] {continue;}
                    let color=&mut pixels[4*i..4*i+3];
                    if alpha==255 {color.copy_from_slice(&f.color[..3]);depth[i]=z;}
                    else {for (dst,src) in color.iter_mut().zip(f.color) {*dst=(f64::from(*dst)*(1.-blend)+f64::from(src)*blend).round_ties_even() as u8;}}
                }
            }
        }
        pixels
    }
}
#[cfg(test)] mod tests {
    use super::*;
    fn face(z:f64,color:[u8;4])->Face {Face{vertices:[[0.,0.,z],[4.,0.,z],[0.,4.,z]],denominator:16.,bounds:[0,0,3,3],color}}
    #[test]fn empty_frame(){assert_eq!(Frame::new(1,1,vec![]).unwrap().render(),vec![220,229,232,255]);}
    #[test]fn depth(){let red=face(2.,[255,0,0,255]);let blue=face(1.,[0,0,255,255]);assert_eq!(&Frame::new(4,4,vec![red,blue]).unwrap().render()[0..4],&[255,0,0,255]);}
    #[test]fn blend(){let red=face(1.,[255,0,0,255]);let blue=face(2.,[0,0,255,128]);assert_eq!(&Frame::new(4,4,vec![red,blue]).unwrap().render()[0..4],&[127,0,128,255]);}
    #[test]fn invalid_size(){assert!(matches!(Frame::new(897,1,vec![]),Err(Error::Bounds)));assert!(matches!(Frame::decode(b"BPR1"),Err(Error::Header)));}
    #[test]fn invalid_face(){let mut f=face(1.,[255,0,0,255]);f.vertices[0][0]=f64::NAN;assert!(matches!(Frame::new(4,4,vec![f]),Err(Error::InvalidFace)));}
    #[test]fn invalid_order(){assert!(matches!(Frame::new(4,4,vec![face(0.,[1,1,1,128]),face(1.,[1,1,1,255])]),Err(Error::Order)));}
    #[test]fn wrong_denominator(){let mut f=face(1.,[255,0,0,255]);f.denominator=1.;assert!(matches!(Frame::new(4,4,vec![f]),Err(Error::InvalidFace)));}
    #[test]fn bounded_work(){let f=Face{vertices:[[0.,0.,0.],[896.,0.,0.],[0.,896.,0.]],denominator:802816.,bounds:[0,0,895,895],color:[0,0,0,255]};assert!(matches!(Frame::new(896,896,vec![f;187]),Err(Error::WorkLimit)));}
}
