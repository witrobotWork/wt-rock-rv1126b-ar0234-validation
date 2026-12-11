// Real Bayer8 bilinear reconstruction. stdin/stdout are binary frames only.
// Built with the existing Windows .NET Framework compiler, no extra packages.
using System;
using System.IO;
class BayerConvert {
 static bool ReadFrame(Stream input,byte[] frame) {
  int n=0;
  while(n<frame.Length){int k=input.Read(frame,n,frame.Length-n);if(k==0){if(n==0)return false;throw new IOException("Truncated Bayer frame");}n+=k;}
  return true;
 }
 static void Convert(byte[] s,byte[] d,int w,int h,string p) {
  for(int y=0;y<h;y++){
   int ym=y>0?y-1:1,yp=y+1<h?y+1:h-2;
   for(int x=0;x<w;x++){
    int xm=x>0?x-1:1,xp=x+1<w?x+1:w-2;
    int v=s[y*w+x],lr=(s[y*w+xm]+s[y*w+xp]+1)/2,ud=(s[ym*w+x]+s[yp*w+x]+1)/2;
    int cross=(s[y*w+xm]+s[y*w+xp]+s[ym*w+x]+s[yp*w+x]+2)/4;
    int diagonal=(s[ym*w+xm]+s[ym*w+xp]+s[yp*w+xm]+s[yp*w+xp]+2)/4;
    int r,g,b;char c=p[(y&1)*2+(x&1)];
    if(c=='r'){r=v;g=cross;b=diagonal;}
    else if(c=='b'){b=v;g=cross;r=diagonal;}
    else{g=v;if(p[(y&1)*2+((x&1)^1)]=='r'){r=lr;b=ud;}else{b=lr;r=ud;}}
    int o=(y*w+x)*3;d[o]=(byte)r;d[o+1]=(byte)g;d[o+2]=(byte)b;
   }
  }
 }
 static int Main(string[] args){
  try{
   int w,h;if(args.Length!=3||!Int32.TryParse(args[0],out w)||!Int32.TryParse(args[1],out h)||w<2||h<2||w>1920||h>1200)throw new ArgumentException("WIDTH HEIGHT bggr|rggb|grbg|gbrg");
   string p=args[2].ToLowerInvariant();if(p!="bggr"&&p!="rggb"&&p!="grbg"&&p!="gbrg")throw new ArgumentException("Unsupported Bayer pattern");
   byte[] src=new byte[w*h],dst=new byte[w*h*3];Stream input=Console.OpenStandardInput(),output=Console.OpenStandardOutput();
   while(ReadFrame(input,src)){Convert(src,dst,w,h,p);output.Write(dst,0,dst.Length);output.Flush();}
   return 0;
  }catch(Exception e){Console.Error.WriteLine(e.Message);return 1;}
 }
}
