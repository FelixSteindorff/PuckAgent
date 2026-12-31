//
//  NanoMuseAllowanceCard.swift
//  nanoMuse
//
//  The one line above the composer when most of the operator's limit for the account is used
//  (NanoMuseAllowance.swift). Android: AllowanceWaysCard.kt.
//

import SwiftUI

/// The one line above the composer at 80 % of the pool (`spend.warn`), once per pool size.
struct NanoMuseAllowanceHeadsUp: View {
    var text: String
    var onHide: () -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: "gauge").font(.system(size: 13, weight: .medium)).foregroundStyle(Color(red: 0.88, green: 0.47, blue: 0.17)).padding(.top, 2)
            Text(text).font(.caption).foregroundStyle(.secondary)
            Spacer(minLength: 4)
            Button(action: onHide) {
                Image(systemName: "xmark").font(.system(size: 11, weight: .semibold)).foregroundStyle(.secondary).padding(3)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text(AppLocalized("Not now")))
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(NanoMuseTones.fill, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
    }
}
