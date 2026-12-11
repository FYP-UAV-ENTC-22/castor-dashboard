import QtQuick
import "."
// Top view in metres, no map tiles needed.
Rectangle {
    id: p
    color: "#1c1c1c"; border.color: T.line; radius: 4; clip: true
    property bool withBase: false
    property var trails: gcs.drones.map(() => [])       // one per card: the team's drones and the payload FC
    Connections { target: gcs; function onTopChanged() { p.step() } }
    function step() {
        for (let i = 0; i < gcs.drones.length; i++) { const d = gcs.drones[i].d; let t = trails[i]; if (!d.live) continue
            if (t.length && Math.hypot(t[t.length - 1][0] - d.x, t[t.length - 1][1] - d.y) > 25) t = trails[i] = []
            const q = t[t.length - 1]; if (!q || Math.hypot(q[0] - d.x, q[1] - d.y) > .1) { t.push([d.x, d.y]); if (t.length > 240) t.shift() } }
        if (visible) c.requestPaint() }
    Canvas { id: c; anchors.fill: parent
        Tip { text: "Top view in metres, north up: where the drones are in relation to each other and to the base (the square). The bar at the bottom is the scale" }
        onWidthChanged: requestPaint(); onHeightChanged: requestPaint()
        onPaint: {
            const g = getContext("2d"), W = width, H = height; g.reset()
            const L = []; for (let i = 0; i < gcs.drones.length; i++) { const d = gcs.drones[i].d; if (d.live) L.push([i, d]) }
            const known = L.some(e => e[1].base_known)
            g.font = "11px 'Open Sans'"
            if (!L.length) { g.fillStyle = T.faint; g.textAlign = "center"; g.fillText("No drone position", W / 2, H / 2); return }
            const xs = L.map(e => e[1].x), ys = L.map(e => e[1].y); if (p.withBase && known) { xs.push(0); ys.push(0) }
            const cx = (Math.min(...xs) + Math.max(...xs)) / 2, cy = (Math.min(...ys) + Math.max(...ys)) / 2
            const span = Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys), 6) * 1.5
            const k = Math.min(W, H) / span, X = x => W / 2 + (x - cx) * k, Y = y => H / 2 - (y - cy) * k
            const raw = 70 / k, e = Math.pow(10, Math.floor(Math.log10(raw))), st = [1, 2, 5, 10].map(m => m * e).find(m => m >= raw)
            g.strokeStyle = "#2b2b2b"; g.lineWidth = 1; g.beginPath()
            for (let x = Math.ceil((cx - W / 2 / k) / st) * st; X(x) < W; x += st) { g.moveTo(X(x), 0); g.lineTo(X(x), H) }
            for (let y = Math.ceil((cy - H / 2 / k) / st) * st; Y(y) > 0; y += st) { g.moveTo(0, Y(y)); g.lineTo(W, Y(y)) }
            g.stroke()
            if (known) { const bx = X(0), by = Y(0)
                if (bx > 8 && bx < W - 8 && by > 8 && by < H - 8) { g.strokeStyle = T.primary; g.lineWidth = 2; g.strokeRect(bx - 5, by - 5, 10, 10); g.fillStyle = T.primary; g.textAlign = "left"; g.fillText("Base", bx + 10, by + 4) }
                else { const a = Math.atan2(by - H / 2, bx - W / 2), r = Math.min((W / 2 - 14) / Math.abs(Math.cos(a) || 1e-9), (H / 2 - 14) / Math.abs(Math.sin(a) || 1e-9)); g.save(); g.translate(W / 2 + r * Math.cos(a), H / 2 + r * Math.sin(a)); g.rotate(a); g.fillStyle = T.primary; g.beginPath(); g.moveTo(8, 0); g.lineTo(-5, -5); g.lineTo(-5, 5); g.fill(); g.restore() } }
            for (const [i, d] of L) { const col = gcs.drones[i].color, t = p.trails[i]
                g.strokeStyle = col; g.globalAlpha = .45; g.lineWidth = 1.5; g.beginPath(); t.forEach((q, n) => n ? g.lineTo(X(q[0]), Y(q[1])) : g.moveTo(X(q[0]), Y(q[1]))); g.stroke(); g.globalAlpha = 1
                g.save(); g.translate(X(d.x), Y(d.y)); if (d.hdg >= 0) g.rotate(d.hdg * Math.PI / 180); g.fillStyle = col; g.beginPath(); g.moveTo(0, -11); g.lineTo(7, 8); g.lineTo(0, 4); g.lineTo(-7, 8); g.closePath(); g.fill(); g.restore()
                g.fillStyle = T.text; g.textAlign = "left"; g.fillText(String(gcs.drones[i].sysid), X(d.x) + 11, Y(d.y) + 4) }
            const px = st * k; g.strokeStyle = T.dim; g.lineWidth = 1.5; g.beginPath(); g.moveTo(12, H - 14); g.lineTo(12 + px, H - 14); g.moveTo(12, H - 18); g.lineTo(12, H - 10); g.moveTo(12 + px, H - 18); g.lineTo(12 + px, H - 10); g.stroke()
            g.fillStyle = T.dim; g.textAlign = "left"; g.fillText(st + " m", 18 + px, H - 10); g.textAlign = "right"; g.fillText("N up", W - 10, H - 10)
        } }
    Row { anchors { right: parent.right; top: parent.top; margins: 6 } spacing: 4
        Btn { text: p.withBase ? "Drones only" : "Show base"; implicitHeight: 24; onClicked: { p.withBase = !p.withBase; c.requestPaint() }
            tip: p.withBase ? "Fit the view to the drones alone" : "Keep the base station in the view as well, however far it is" }
        Btn { text: "Clear trails"; implicitHeight: 24; tip: "Forget the paths flown so far"; onClicked: { p.trails = [[], [], [], []]; c.requestPaint() } } }
}
