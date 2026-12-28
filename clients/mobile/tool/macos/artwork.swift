// Rebuild the app icon set from clients/mobile:
// swift tool/macos/artwork.swift icons macos/Runner/Assets.xcassets/AppIcon.appiconset
import CoreGraphics
import CoreText
import Foundation
import ImageIO

typealias Point = CGPoint
let rgb = CGColorSpace(name: CGColorSpace.sRGB)!
let center = Point(x: 512, y: 512)
func color(_ value: Int, _ alpha: CGFloat = 1) -> CGColor {
    let components = [16, 8, 0].map { CGFloat((value >> $0) & 255) / 255 }
    return CGColor(colorSpace: rgb, components: components + [alpha])!
}

func gradient(_ colors: [CGColor]) -> CGGradient {
    CGGradient(colorsSpace: rgb, colors: colors as CFArray, locations: nil)!
}

extension CGContext {
    func saved(_ draw: () -> Void) {
        saveGState()
        defer { restoreGState() }
        draw()
    }

    func mask(_ path: CGPath, _ draw: () -> Void) {
        saved {
            addPath(path)
            clip()
            draw()
        }
    }

    func light(_ p: Point, _ radius: CGFloat, _ tint: Int, _ intensity: CGFloat) {
        drawRadialGradient(gradient([color(tint, intensity), color(tint, intensity * 0.30), color(tint, 0)]),
                           startCenter: p, startRadius: 0, endCenter: p, endRadius: radius, options: [])
    }

    func line(_ path: CGPath, _ width: CGFloat, _ tint: CGColor) {
        setStrokeColor(tint)
        setLineWidth(width)
        addPath(path)
        strokePath()
    }

    func sphere(_ p: Point, _ r: CGFloat, _ tint: Int) {
        light(p, r * 2.5, tint, 0.7)
        let circle = CGPath(ellipseIn: CGRect(x: p.x-r, y: p.y-r, width: r*2, height: r*2), transform: nil)
        mask(circle) {
            drawRadialGradient(gradient([color(0xffffff), color(tint), color(0x4958ba)]),
                               startCenter: Point(x: p.x-r*0.32, y: p.y-r*0.4), startRadius: 0,
                               endCenter: p, endRadius: r*1.25, options: [.drawsAfterEndLocation])
        }
        line(circle, r * 0.036, color(0xf0feff, 0.8))
    }
}

// One optical drawing, in 1024-point units. Thin orbit details disappear at Dock sizes.
func icon(_ c: CGContext, _ pixels: Int) {
    let pixelScale = CGFloat(pixels) / 1024
    let side: CGFloat = pixels <= 32 ? 910 : 824
    let m = (1024 - side) / 2
    let tile = CGPath(roundedRect: CGRect(x: m, y: m, width: side, height: side),
                      cornerWidth: side*0.223, cornerHeight: side*0.223, transform: nil)
    c.saved {
        c.setShadow(offset: CGSize(width: 0, height: -15 * pixelScale),
                    blur: 22 * pixelScale, color: color(0x010520, 0.38))
        c.setFillColor(color(0x0d1637))
        c.addPath(tile)
        c.fillPath()
    }
    c.mask(tile) {
        c.drawLinearGradient(gradient([color(0x294170),color(0x111e44),color(0x080d29)]),
                             start: .zero, end: Point(x: 380, y: 955), options: [.drawsAfterEndLocation])
        c.light(Point(x: 280, y: 324), 450, 0x1674a2, 0.57)
        c.light(Point(x: 742, y: 692), 370, 0x743bea, 0.43)
        c.line(tile, 10, color(0x97caff, 0.26))
        c.saved {
            c.translateBy(x: 512, y: 512)
            c.rotate(by: -0.57)
            for (r, a) in [(CGFloat(373), CGFloat(0.68)), (420, 0.25)] where r < 400 || pixels > 48 {
                let orbit = CGPath(ellipseIn: CGRect(x: -r, y: -r*0.46, width: 2*r, height: r*0.92), transform: nil)
                c.line(orbit, pixels <= 32 ? 20 : 5, color(0xaadfff, a))
            }
        }
        c.setLineCap(.round)
        let s = CGMutablePath()
        s.move(to: Point(x: 669, y: 315))
        s.addCurve(to: center, control1: Point(x: 461, y: 135), control2: Point(x: 153, y: 423))
        s.addCurve(to: Point(x: 355, y: 709), control1: Point(x: 871, y: 601), control2: Point(x: 563, y: 889))
        let echo = CGMutablePath()
        echo.move(to: Point(x: 359, y: 340))
        echo.addCurve(to: center, control1: Point(x: 389, y: 150), control2: Point(x: 822, y: 381))
        echo.addCurve(to: Point(x: 665, y: 684), control1: Point(x: 202, y: 643), control2: Point(x: 635, y: 874))
        c.line(echo, 28, color(0x73acf8, 0.66))
        c.saved {
            c.setShadow(offset: .zero, blur: 68 * pixelScale, color: color(0x56d6ff, 0.78))
            c.line(s, 85, color(0x63afff))
        }
        let outline = s.copy(strokingWithWidth: pixels <= 32 ? 123 : 97,
                             lineCap: .round, lineJoin: .round, miterLimit: 1)
        c.mask(outline) {
            c.drawLinearGradient(gradient([color(0x3be7ff), color(0x88fff7),color(0x61d5ff),
                                           color(0x9195ff),color(0xedbbff)]),
                                 start: Point(x: 565,y: 213), end: Point(x: 440,y: 789),
                                 options: [.drawsBeforeStartLocation, .drawsAfterEndLocation])
            c.light(Point(x: 633, y: 280), 166, 0xffffff, 0.78)
            c.light(Point(x: 385, y: 744), 162, 0xb77fff, 0.9)
        }
        c.line(outline, 4, color(0xf1feff,0.54))
        c.sphere(Point(x: 198, y: 713), pixels <= 32 ? 51 : 35, 0x5ff6ff)
        c.sphere(Point(x: 826, y: 311), pixels <= 32 ? 51 : 35, 0xd1b1ff)
        c.light(center, 132, 0x89eeff, 1)
        c.sphere(center, 60, 0xb3ffff)
        c.light(center, 67, 0xffffff, 1)
    }
}

// Finder supplies the interactive bundle and folder icons at (160,224) and (480,224).
func installer(_ c: CGContext) {
    c.drawLinearGradient(gradient([color(0xeef9ff), color(0xdce7ff), color(0xe6e2fc)]),
                         start: .zero, end: Point(x: 460, y: 400), options: [.drawsAfterEndLocation])
    c.light(Point(x: 32, y: 120), 344, 0x67efff, 0.48)
    c.light(Point(x: 600, y: 290), 312, 0xb5a0ff, 0.56)
    c.light(Point(x: 340, y: 35), 376, 0xffffff, 0.97)

    c.saved {
        c.translateBy(x: 320, y: 200)
        c.rotate(by: -0.31)
        for radius in [CGFloat(190), 211, 244] {
            let orbit = CGPath(ellipseIn: CGRect(x: -406, y: -radius, width: 812, height: radius*2), transform: nil)
            c.line(orbit, 1, color(0xffffff, 0.85))
        }
        for (theta, tint) in [(CGFloat(0.89), 0x9a8cff), (2.04, 0x959aff), (3.99, 0x49dfff), (5.26, 0x86bdff)] {
            c.sphere(Point(x: 406*cos(theta), y: 211*sin(theta)), 5.5, tint)
        }
    }
    for x in [CGFloat(160), 480] {
        let point = Point(x: x, y: 224)
        c.light(point, 122, 0xffffff, 0.95)
        c.saved {
            c.translateBy(x: x, y: 224)
            for radius in [CGFloat(72), 80] {
                let arc = CGMutablePath()
                arc.addArc(center: .zero, radius: radius, startAngle: 0.63 * .pi, endAngle: 2.37 * .pi, clockwise: false)
                c.line(arc, 1, color(0xffffff, 0.95))
            }
        }
    }
    c.setLineCap(.round)
    c.setLineJoin(.round)
    let arrow = CGMutablePath()
    arrow.move(to: Point(x: 295, y: 224))
    arrow.addLine(to: Point(x: 366, y: 224))
    arrow.move(to: Point(x: 348, y: 207))
    arrow.addLine(to: Point(x: 366, y: 224))
    arrow.addLine(to: Point(x: 348, y: 241))
    c.line(arrow, 5, color(0x555bc1))
    for i in 0..<3 {
        c.setFillColor(color(0x386fd3, CGFloat(i+1) / 4))
        c.fillEllipse(in: CGRect(x: 256 + i * 12, y: 221, width: 6, height: 6))
    }
    func title(_ text: String, font: String, size: CGFloat, baseline: CGFloat, tint: Int) {
        let line = CTLineCreateWithAttributedString(NSAttributedString(string: text, attributes: [
            .init(kCTFontAttributeName as String): CTFontCreateWithName(font as CFString, size, nil),
            .init(kCTForegroundColorAttributeName as String): color(tint)
        ]))
        c.saved {
            c.translateBy(x: 320, y: baseline)
            c.scaleBy(x: 1, y: -1)
            c.textMatrix = .identity
            c.textPosition = Point(x: -CTLineGetTypographicBounds(line, nil, nil, nil) / 2, y: 0)
            CTLineDraw(line, c)
        }
    }
    title("Spinal", font: "HelveticaNeue-Bold", size: 37, baseline: 74, tint: 0x13274b)
    title("将 Spinal 拖入「应用程序」文件夹", font: "PingFangSC-Medium", size: 16, baseline: 111, tint: 0x354d77)
}

func png(_ file: URL, width: Int, height: Int, scale: CGFloat, draw: (CGContext) -> Void) {
    let context = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                            space: rgb, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    context.translateBy(x: 0, y: CGFloat(height))
    context.scaleBy(x: scale, y: -scale)
    draw(context)
    let destination = CGImageDestinationCreateWithURL(file as CFURL, "public.png" as CFString, 1, nil)!
    CGImageDestinationAddImage(destination, context.makeImage()!, nil)
    precondition(CGImageDestinationFinalize(destination))
}

let args = CommandLine.arguments
guard args.count == 3 else { fatalError("usage: artwork.swift icons|background OUTPUT_DIR") }
let dir = URL(fileURLWithPath: args[2], isDirectory: true)
try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
switch args[1] {
case "icons":
    for size in [16,32,64,128,256,512,1024] {
        png(dir.appendingPathComponent("app_icon_\(size).png"), width: size, height: size,
            scale: CGFloat(size)/1024) { icon($0, size) }
    }
case "background":
    png(dir.appendingPathComponent("installer.png"), width: 640, height: 400, scale: 1, draw: installer)
    png(dir.appendingPathComponent("installer@2x.png"), width: 1280, height: 800, scale: 2, draw: installer)
default: fatalError("unknown target")
}
