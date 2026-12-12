import Foundation
import CoreGraphics
import ImageIO
import Vision

struct Word: Encodable {
    let text: String
    let x: Double
    let y: Double
    let w: Double
    let h: Double
    let confidence: Float
}

// 坐标以左上角为原点，保留单元格位置供复核。
func recognize(_ image: CGImage, _ y0: Int, _ total: Int) throws -> [Word] {
    let factor = min(4, 1600 / Double(image.width), 5100 / Double(image.height))
    let w = Int(Double(image.width) * factor), h = Int(Double(image.height) * factor)
    guard let ctx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8,
            bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
            bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else {
        throw NSError(domain: "无法建立图像", code: 2)
    }
    ctx.interpolationQuality = .high
    ctx.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
    guard let scaled = ctx.makeImage() else { throw NSError(domain: "缩放失败", code: 3) }
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.recognitionLanguages = ["zh-Hans", "en-US"]
    request.usesLanguageCorrection = false
    try VNImageRequestHandler(cgImage: scaled, options: [:]).perform([request])
    return (request.results ?? []).compactMap { observation in
        guard let candidate = observation.topCandidates(1).first else { return nil }
        let b = observation.boundingBox
        return Word(text: candidate.string, x: b.minX, y: (Double(y0)+(1-b.maxY)*Double(image.height))/Double(total),
                    w: b.width, h: b.height*Double(image.height)/Double(total), confidence: candidate.confidence)
    }
}

func readChart(_ path:String) throws -> [Word] {
    guard let src = CGImageSourceCreateWithURL(URL(fileURLWithPath:path) as CFURL,nil),
          let im = CGImageSourceCreateImageAtIndex(src,0,nil) else { throw NSError(domain:"图像打不开",code:1) }
    let h=im.height, w=im.width
    if 2*h < 3*w { return try recognize(im,0,h) }
    let mid=h/2, overlap=min(mid/3,max(48,h/30))
    guard let top=im.cropping(to:CGRect(x:0,y:0,width:w,height:mid+overlap)),
          let bottom=im.cropping(to:CGRect(x:0,y:mid-overlap,width:w,height:h-mid+overlap)) else {
        throw NSError(domain:"分片失败",code:2)
    }
    let a=try recognize(top,0,h)
    let b=try recognize(bottom,mid-overlap,h)
    // 在重叠区按原图上的中心位置去重。只合并文本和位置均一致的框。
    var result=a
    for v in b {
        if !a.contains(where:{ $0.text==v.text && abs($0.y+$0.h/2-v.y-v.h/2)<0.45*min(v.h,$0.h) && abs($0.x-v.x)<0.03 }) {
            result.append(v)
        }
    }
    return result
}
let encoder=JSONEncoder()
encoder.outputFormatting=[.sortedKeys,.withoutEscapingSlashes]
for path in CommandLine.arguments.dropFirst() {
    do {
        let words=try autoreleasepool { try readChart(path) }
        let output=try encoder.encode([path:words])
        print(String(decoding:output,as:UTF8.self))
        fflush(stdout)
    } catch {
        FileHandle.standardError.write(Data("\(path) 识图失败 \(error)\n".utf8))
        exit(1)
    }
}
