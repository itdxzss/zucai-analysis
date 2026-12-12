// 只读查看证据的表头、当日行和末栏。仅在本机临时存缩览，无法判读时打开原图。
import Foundation
import CoreGraphics
import ImageIO
import CoreText
let a = CommandLine.arguments
let large=ProcessInfo.processInfo.environment["ZOOM"]=="1"
let width=large ? 600 : 392, height=large ? 194 : 128, cols=large ? 2 : 3
let n=a.count-2
let w=width*cols,h=height*((n+cols-1)/cols)
let c=CGContext(data:nil,width:w,height:h,bitsPerComponent:8,bytesPerRow:0,space:CGColorSpaceCreateDeviceRGB(),bitmapInfo:CGImageAlphaInfo.noneSkipLast.rawValue)!
c.setFillColor(gray:1,alpha:1)
c.fill(CGRect(x:0,y:0,width:w,height:h))
c.interpolationQuality = .high
for (i,arg) in a.dropFirst(2).enumerated(){
 let parts=arg.components(separatedBy:"~")
 guard let src=CGImageSourceCreateWithURL(URL(fileURLWithPath:parts[1]) as CFURL,nil),
       let im=CGImageSourceCreateImageAtIndex(src,0,nil) else {continue}
 let x=(i%cols)*width, y=h-(i/cols+1)*height
 let label=NSAttributedString(string:parts[0],attributes:[NSAttributedString.Key(kCTFontAttributeName as String):CTFontCreateWithName("Menlo-Bold" as CFString,14,nil)])
 c.textPosition=CGPoint(x:x+1,y:y+height-15)
 CTLineDraw(CTLineCreateWithAttributedString(label),c)
 let dw=width-38, dh=Int(Double(dw)/Double(im.width)*Double(im.height))
 let y1=Int((Double(parts[2]) ?? 0.04)*Double(dh))
 let y2=Int((Double(parts[3]) ?? 1.0)*Double(dh))
 let rects=large ? [(y+69,123,max(0,y1-40)),(y+1,67,max(0,min(dh-67,y2-32)))] : [(y+43,83,max(0,y1-23)),(y+1,41,max(0,min(dh-41,y2-22)))]
 for (dest,sz,top) in rects {
    c.saveGState()
    c.clip(to:CGRect(x:x+32,y:dest,width:dw,height:sz))
    c.draw(im,in:CGRect(x:x+32,y:dest+sz+top-dh,width:dw,height:dh))
    c.restoreGState()
 }
}
let dst=CGImageDestinationCreateWithURL(URL(fileURLWithPath:a[1]) as CFURL,"public.png" as CFString,1,nil)!
CGImageDestinationAddImage(dst,c.makeImage()!,nil)
if !CGImageDestinationFinalize(dst){exit(2)}
