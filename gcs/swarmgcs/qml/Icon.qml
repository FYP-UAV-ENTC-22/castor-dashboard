import QtQuick
import "."
Canvas {
    id: c
    property string name
    property color color: T.text
    property real level: 1
    width: 22; height: 22
    onColorChanged: requestPaint(); onNameChanged: requestPaint(); onLevelChanged: requestPaint(); onWidthChanged: requestPaint()
    onPaint: {
        const g = getContext("2d"), s = width / 24; g.reset(); g.scale(s, s)
        g.strokeStyle = color; g.fillStyle = color; g.lineWidth = 1.7; g.lineCap = "round"; g.lineJoin = "round"
        const ln = (...p) => { g.beginPath(); g.moveTo(p[0], p[1]); for (let i = 2; i < p.length; i += 2) g.lineTo(p[i], p[i + 1]); g.stroke() }
        const ci = (x, y, r, f) => { g.beginPath(); g.arc(x, y, r, 0, 2 * Math.PI); f ? g.fill() : g.stroke() }
        const ar = (x, y, r, a, b) => { g.beginPath(); g.arc(x, y, r, a * Math.PI / 180, b * Math.PI / 180); g.stroke() }
        if (name === "fly") { ci(5, 5, 3); ci(19, 5, 3); ci(5, 19, 3); ci(19, 19, 3); ln(7.2, 7.2, 16.8, 16.8); ln(16.8, 7.2, 7.2, 16.8); g.fillRect(9.5, 9.5, 5, 5) }
        else if (name === "base") { ln(12, 11, 12, 22); ln(12, 14, 6, 22); ln(12, 14, 18, 22); ci(12, 8, 2, true); ar(12, 8, 5, -50, 50); ar(12, 8, 5, 130, 230); ar(12, 8, 9, -45, 45); ar(12, 8, 9, 135, 225) }
        else if (name === "radio") { g.strokeRect(4, 12, 16, 9); ln(16, 12, 16, 3); ci(8, 16.5, 1.6, true); ln(12, 16.5, 17, 16.5) }
        else if (name === "corr") { ln(3, 8, 18, 8); ln(14, 4, 18, 8, 14, 12); ln(21, 16, 6, 16); ln(10, 12.5, 6, 16, 10, 20) }
        else if (name === "setup") { for (const [y, x] of [[5, 15], [12, 8], [19, 17]]) { ln(3, y, 21, y); g.save(); g.fillStyle = T.toolbar; ci(x, y, 2.8, true); g.restore(); ci(x, y, 2.8) } }
        else if (name === "fleet") { for (const y of [3.5, 10, 16.5]) { g.strokeRect(4, y, 16, 4.5); ci(7.5, y + 2.25, 1.1, true) } }
        else if (name === "ctrl") { g.strokeRect(3, 4, 18, 16); ln(3, 9, 21, 9); ci(6.5, 13.5, 1.2, true); ln(9.5, 13.5, 17.5, 13.5); ci(6.5, 17, 1.2, true); ln(9.5, 17, 15, 17) }
        else if (name === "term") { g.strokeRect(2.5, 4, 19, 16); ln(6.5, 9, 10, 12, 6.5, 15); ln(12, 15.5, 17, 15.5) }
        else if (name === "desk") { g.strokeRect(2.5, 4, 19, 12.5); ln(12, 16.5, 12, 20.5); ln(7.5, 20.5, 16.5, 20.5) }
        else if (name === "qgc") { ci(12, 12, 9.2); ln(12, 5.5, 16, 16.5, 12, 14, 8, 16.5, 12, 5.5) }
        else if (name === "lora") { g.strokeRect(3, 14, 10, 7); ci(8, 17.5, 1.2, true); ln(13, 14, 15.5, 9); ar(15.5, 9, 3, -95, 5); ar(15.5, 9, 6, -95, 5) }
        else if (name === "wifi") { ci(12, 19, 1.8, true); ar(12, 19, 6, -135, -45); ar(12, 19, 11, -135, -45); ar(12, 19, 16, -132, -48) }
        else if (name === "wired") { g.strokeRect(4, 5, 16, 11); for (const x of [8, 12, 16]) ln(x, 5, x, 9); ln(12, 16, 12, 21) }
        else if (name === "refresh") { ar(12, 12, 8, -30, 250); ln(19.4, 2.8, 19, 8, 13.8, 7.6) }
        else if (name === "flag") { ln(6, 22, 6, 3); g.beginPath(); g.moveTo(6, 4); g.lineTo(19, 4); g.lineTo(15, 8.5); g.lineTo(19, 13); g.lineTo(6, 13); g.fill() }
        else if (name === "voice" || name === "mute") { g.beginPath(); g.moveTo(3, 9); g.lineTo(7, 9); g.lineTo(12, 4.5); g.lineTo(12, 19.5); g.lineTo(7, 15); g.lineTo(3, 15); g.closePath(); g.fill()
            if (name === "mute") { ln(15.5, 9, 21.5, 15); ln(21.5, 9, 15.5, 15) } else { ar(12, 12, 5, -40, 40); ar(12, 12, 9, -45, 45) } }
        else if (name === "sat") { g.save(); g.translate(12, 12); g.rotate(-Math.PI / 4); g.strokeRect(-2.5, -3, 5, 6); g.strokeRect(-10, -2, 5.5, 4); g.strokeRect(4.5, -2, 5.5, 4); ln(0, 3, 0, 6); g.restore(); ar(17, 17, 4, 0, 90) }
        else if (name === "batt") { g.strokeRect(2, 7, 17, 10); g.fillRect(20, 10, 2, 4); if (level > 0) g.fillRect(4, 9, 13 * Math.min(1, level), 6) }
        else if (name === "link") { const n = level; for (let i = 0; i < 4; i++) { g.globalAlpha = i < n ? 1 : .22; g.fillRect(3 + i * 5, 17 - i * 4, 3.4, 4 + i * 4) } }
    }
}
