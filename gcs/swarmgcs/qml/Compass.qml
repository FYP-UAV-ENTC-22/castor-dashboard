import QtQuick
import "."
Canvas {
    id: c
    property real hdg: -1
    property real brg: -1
    property color tint: T.text
    width: 104; height: 104
    onHdgChanged: requestPaint(); onBrgChanged: requestPaint(); onTintChanged: requestPaint()
    onPaint: {
        const g = getContext("2d"), R = width / 2, on = hdg >= 0; g.reset(); g.translate(R, R)
        g.beginPath(); g.arc(0, 0, R - 1, 0, 2 * Math.PI); g.fillStyle = "#1c1c1c"; g.fill(); g.strokeStyle = T.line; g.lineWidth = 1; g.stroke()
        g.save(); g.rotate(-(on ? hdg : 0) * Math.PI / 180); g.strokeStyle = on ? T.dim : T.faint; g.textAlign = "center"; g.textBaseline = "middle"
        for (let a = 0; a < 360; a += 15) { g.save(); g.rotate(a * Math.PI / 180); g.lineWidth = a % 90 ? 1 : 1.6; g.beginPath(); g.moveTo(0, -R + 3); g.lineTo(0, -R + (a % 45 ? 6 : 9)); g.stroke()
            if (a % 90 === 0) { g.translate(0, -R + 16); g.rotate((on ? hdg - a : -a) * Math.PI / 180); g.fillStyle = !on ? T.faint : a === 0 ? T.state("bad") : T.text; g.font = "600 10px 'Open Sans'"; g.fillText("NESW"[a / 90], 0, 0) } g.restore() }
        if (on && brg >= 0) { g.save(); g.rotate(brg * Math.PI / 180); g.fillStyle = T.primary; g.beginPath(); g.moveTo(0, -R + 1); g.lineTo(-5, -R + 10); g.lineTo(5, -R + 10); g.fill(); g.restore() }
        g.restore()
        g.fillStyle = on ? c.tint : T.faint; g.beginPath(); g.moveTo(0, -22); g.lineTo(9, 5); g.lineTo(0, 0); g.lineTo(-9, 5); g.closePath(); g.fill()
        g.fillStyle = on ? T.text : T.faint; g.font = "10px 'Open Sans'"; g.textAlign = "center"; g.fillText(on ? ("00" + Math.round(hdg) % 360).slice(-3) + "°" : "--", 0, 18)
    }
}
