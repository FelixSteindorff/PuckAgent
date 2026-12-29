//
//  NanoMuseBrandMark.swift
//  nanoMuse
//
//  The app icon as a view, for the pages that stand for the app rather than
//  for the agent (docs/brand.md): the sign-in page of the first run. The same
//  shape as scripts/puck_icons.py, in tile coordinates (100 x 100), so it needs
//  no asset and matches the icon on the home screen.
//

import SwiftUI

/// The letter P with its round foot.
struct NanoMuseMarkShape: Shape {
    func path(in rect: CGRect) -> Path {
        let s = min(rect.width, rect.height) / 100
        let ox = rect.minX + (rect.width - 100 * s) / 2
        let oy = rect.minY + (rect.height - 100 * s) / 2
        func p(_ x: CGFloat, _ y: CGFloat) -> CGPoint { CGPoint(x: ox + x * s, y: oy + y * s) }
        var path = Path()
        path.move(to: p(26, 78))
        path.addLine(to: p(26, 39))
        path.addCurve(to: p(45, 21), control1: p(26, 27), control2: p(34, 21))
        path.addLine(to: p(54, 21))
        path.addCurve(to: p(76, 41), control1: p(68, 21), control2: p(76, 29))
        path.addCurve(to: p(54, 61), control1: p(76, 53), control2: p(67, 61))
        path.addLine(to: p(38, 61))
        path.addLine(to: p(38, 78))
        path.addCurve(to: p(32, 84), control1: p(38, 81.31), control2: p(35.31, 84))
        path.addCurve(to: p(26, 78), control1: p(28.69, 84), control2: p(26, 81.31))
        path.closeSubpath()
        path.move(to: p(38, 39))
        path.addLine(to: p(38, 49))
        path.addLine(to: p(54, 49))
        path.addCurve(to: p(64, 41), control1: p(60.2, 49), control2: p(64, 46.3))
        path.addCurve(to: p(54, 33), control1: p(64, 36), control2: p(60.2, 33))
        path.addLine(to: p(45, 33))
        path.addCurve(to: p(38, 39), control1: p(40.5, 33), control2: p(38, 35))
        path.closeSubpath()
        return path
    }
}

/// The icon tile: midnight blue, the lavender P and the amber dot.
struct NanoMuseBrandMark: View {
    var size: CGFloat = 72

    private var tile: RoundedRectangle {
        RoundedRectangle(cornerRadius: size * 0.27, style: .continuous)
    }

    private static func color(_ r: Int, _ g: Int, _ b: Int) -> Color {
        Color(red: Double(r) / 255, green: Double(g) / 255, blue: Double(b) / 255)
    }

    var body: some View {
        ZStack {
            tile.fill(Self.color(0x12, 0x18, 0x2C))
            ZStack {
                NanoMuseMarkShape()
                    .fill(Self.color(0xF1, 0xED, 0xFF), style: FillStyle(eoFill: true))
                Circle()
                    .fill(Self.color(0xFF, 0xC2, 0x77))
                    .frame(width: size * 0.16, height: size * 0.16)
                    .position(x: size * 0.83, y: size * 0.19)
            }
            .scaleEffect(0.89)
        }
        .frame(width: size, height: size)
        .overlay(tile.stroke(Self.color(0x3B, 0x44, 0x68), lineWidth: 1))
        .accessibilityHidden(true)
    }
}
