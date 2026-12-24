// Made from design/tokens.json by design/export.py. Do not edit.

import SwiftUI
import UIKit

/// Each color changes by itself between light and dark.
enum Tint {
    static let paper = color(0xF4F7F6, 0x0E1614)
    static let card = color(0xFFFFFF, 0x17211E)
    static let ink = color(0x14231F, 0xE8EFEC)
    static let softInk = color(0x4A5C56, 0xAEBDB8)
    static let line = color(0x8A9A95, 0x75877F)
    static let hairline = color(0xD5DEDB, 0x2C3A36)
    static let brand = color(0x0B5D4B, 0x7FD6BD)
    static let brandDark = color(0x084438, 0xA8E6D4)
    static let onBrand = color(0xFFFFFF, 0x0A1F19)
    static let good = color(0x0B5D4B, 0x7FD6BD)
    static let bad = color(0x9C2419, 0xFFA79C)
    static let wait = color(0x7A4B00, 0xF2C46D)
    static let bench = color(0xE6EDEA, 0x0E1614)
    static let mast = color(0x0C3B31, 0x0C2C25)
    static let onMast = color(0xFFFFFF, 0xEEF5F2)
    static let onMastSoft = color(0xB9D3CB, 0xA9C6BD)
    static let mastLight = color(0x1C5447, 0x1A453B)
    static let signal = color(0xFFC72C, 0xFFC72C)
    static let signalDark = color(0xF0B400, 0xFFD766)
    static let onSignal = color(0x14231F, 0x14231F)
    static let brandSoft = color(0xCBE3D9, 0x1B3A32)
    static let goodSoft = color(0xD3EADF, 0x163B31)
    static let badSoft = color(0xF9DCD7, 0x47221D)
    static let waitSoft = color(0xFCEBC7, 0x3B2E13)
    static let plainSoft = color(0xEEF3F1, 0x1F2C28)

    private static func color(_ light: UInt32, _ dark: UInt32) -> Color {
        Color(uiColor: UIColor { about in
            let value = about.userInterfaceStyle == .dark ? dark : light
            func part(_ shift: UInt32) -> CGFloat { CGFloat(value >> shift & 0xFF) / 255 }
            return UIColor(red: part(16), green: part(8), blue: part(0), alpha: 1)
        })
    }
}

enum Space {
    static let small: CGFloat = 8
    static let medium: CGFloat = 16
    static let large: CGFloat = 24
    static let cardRadius: CGFloat = 10
    static let controlRadius: CGFloat = 10
    static let docketRadius: CGFloat = 14
    static let paperRadius: CGFloat = 4
    static let target: CGFloat = 44
}
