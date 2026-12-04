import QtQuick
import "."
Rectangle {
    id: v
    property var drone
    readonly property var d: drone.d
    readonly property bool lost: d.linkS === "bad"
    color: T.panel; radius: 4; border.width: 1; border.color: lost || d.batS === "bad" ? T.state("bad") : T.line; clip: true
    opacity: d.seen ? 1 : .6
    Rectangle { id: head; x: 1; y: 1; width: parent.width - 2; height: 38; radius: 3; color: T.panelHead
        Rectangle { width: 4; height: parent.height; color: v.drone.color }
        Label_ { x: 14; height: parent.height; text: v.d.name || ""; font.pixelSize: T.head; font.weight: Font.DemiBold; width: parent.width - 130 }
        Row { anchors { right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter } spacing: 6
            Label_ { text: v.d.link || ""; color: T.state(v.d.linkS); font.pixelSize: T.small; height: 20 }
            Icon { name: "link"; width: 18; height: 18; color: T.state(v.d.linkS); level: !v.d.seen || v.lost ? 0 : v.d.linkS === "warn" ? 1 : v.d.lossS === "warn" ? 2 : parseFloat(v.d.loss) > 4 ? 3 : 4 } } }
    Item { id: mode; anchors { top: head.bottom; left: parent.left; right: parent.right } height: 50
        Label_ { x: 14; y: 6; text: v.d.mode || ""; font.pixelSize: T.mode; font.weight: Font.DemiBold; color: T.state(v.d.modeS); width: parent.width - 120; height: 24 }
        Label_ { x: 14; y: 30; text: v.d.state || ""; font.pixelSize: T.small; color: v.d.stateS === "norm" ? T.dim : T.state(v.d.stateS); height: 16 }
        Rectangle { visible: !!v.d.seen; anchors { right: parent.right; rightMargin: 12; verticalCenter: parent.verticalCenter } width: ar.implicitWidth + 20; height: 24; radius: 3
            color: v.d.armedS === "warn" ? T.bar("warn") : v.d.armedS === "bad" ? T.bar("bad") : "transparent"; border.width: v.d.armedS === "norm" || v.d.armedS === "off" ? 1 : 0; border.color: T.line
            Label_ { id: ar; anchors.centerIn: parent; text: v.d.armed || ""; font.pixelSize: T.small; color: v.d.armedS === "off" ? T.faint : T.text } } }
    Rectangle { id: l1; anchors.top: mode.bottom; width: parent.width; height: 1; color: T.line }
    Item { id: inst; anchors { top: l1.bottom; left: parent.left; right: parent.right } height: 124
        Compass { id: comp; x: 12; y: 10; hdg: v.d.hdg ?? -1; brg: v.d.brg ?? -1; tint: v.drone.color }
        Column { anchors { left: comp.right; leftMargin: 14; right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter } spacing: 10
            Row { spacing: 8; width: parent.width
                Icon { name: "sat"; color: T.state(v.d.gpsS); anchors.verticalCenter: parent.verticalCenter }
                Column { width: parent.width - 30
                    Label_ { text: v.d.gps || ""; color: T.state(v.d.gpsS); font.pixelSize: T.value; font.weight: Font.DemiBold; width: parent.width }
                    Label_ { text: v.d.sats || ""; color: v.d.satsS === "norm" ? T.dim : T.state(v.d.satsS); font.pixelSize: T.small; width: parent.width } } }
            Row { spacing: 8; width: parent.width
                Icon { name: "batt"; level: v.d.pct > 0 ? v.d.pct / 100 : 0; color: T.state(v.d.batS); anchors.verticalCenter: parent.verticalCenter }
                Column { width: parent.width - 30
                    Label_ { text: v.d.bat || ""; color: T.state(v.d.batS); font.pixelSize: T.value; font.weight: Font.DemiBold; width: parent.width }
                    Label_ { text: v.d.batd || ""; color: v.d.batdS === "norm" ? T.dim : T.faint; font.pixelSize: T.small; width: parent.width } } } } }
    Rectangle { id: l2; anchors.top: inst.bottom; width: parent.width; height: 1; color: T.line }
    Grid { id: vals; anchors { top: l2.bottom; topMargin: 6; left: parent.left; leftMargin: 14; right: parent.right } columns: 3
        Repeater { model: [["Height", "alt"], ["Speed", "speed"], ["Climb", "climb"], ["To base", "base"], ["Nearest", "near"], ["Loss (10 s)", "loss"], ["Flight time", "flight"], ["Arms", "arms"]]
            Item { required property var modelData; width: vals.width / 3; height: 42
                Label_ { text: modelData[0]; color: T.dim; font.pixelSize: T.small; height: 16 }
                Label_ { y: 16; text: v.d[modelData[1]] || ""; color: T.state(v.d[modelData[1] + "S"]); font.pixelSize: T.head; height: 22; width: parent.width - 4 } } } }
    Label_ { anchors { left: parent.left; leftMargin: 14; right: parent.right; rightMargin: 8; bottom: parent.bottom; bottomMargin: 8 } text: v.d.pos || ""; color: v.d.posS === "norm" ? T.dim : T.faint; font.pixelSize: T.small }
}
