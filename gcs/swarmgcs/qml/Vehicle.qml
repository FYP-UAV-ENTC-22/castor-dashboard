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
        Label_ { x: 14; height: parent.height; text: v.d.name || ""; font.pixelSize: T.head; font.weight: Font.DemiBold; width: parent.width - 130
            Tip { text: "This drone's name and MAVLink ID. The names are set in Setup, Drones" } }
        Row { anchors { right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter } spacing: 6
            Label_ { text: v.d.link || ""; color: T.state(v.d.linkS); font.pixelSize: T.small; height: 20
                Tip { text: "How long ago the last telemetry came over the radio" } }
            Icon { name: "link"; width: 18; height: 18; color: T.state(v.d.linkS); level: !v.d.seen || v.lost ? 0 : v.d.linkS === "warn" ? 1 : v.d.lossS === "warn" ? 2 : parseFloat(v.d.loss) > 4 ? 3 : 4
                Tip { text: "The radio link: full bars means fresh telemetry and few lost packets" } } } }
    Item { id: mode; anchors { top: head.bottom; left: parent.left; right: parent.right } height: 50
        Label_ { x: 14; y: 6; text: v.d.mode || ""; font.pixelSize: T.mode; font.weight: Font.DemiBold; color: T.state(v.d.modeS); width: parent.width - 120; height: 24
            Tip { text: "The flight mode the drone is in. This dashboard never changes it" } }
        Label_ { x: 14; y: 30; text: v.d.state || ""; font.pixelSize: T.small; color: v.d.stateS === "norm" ? T.dim : T.state(v.d.stateS); height: 16
            Tip { text: "What the drone says about itself: failsafes and what it is doing" } }
        Rectangle { visible: !!v.d.seen; anchors { right: parent.right; rightMargin: 12; verticalCenter: parent.verticalCenter } width: ar.implicitWidth + 20; height: 24; radius: 3
            color: v.d.armedS === "warn" ? T.bar("warn") : v.d.armedS === "bad" ? T.bar("bad") : "transparent"; border.width: v.d.armedS === "norm" || v.d.armedS === "off" ? 1 : 0; border.color: T.line
            Label_ { id: ar; anchors.centerIn: parent; text: v.d.armed || ""; font.pixelSize: T.small; color: v.d.armedS === "off" ? T.faint : T.text }
            Tip { text: "Armed or disarmed, and how long it has been armed. Nothing here arms a drone" } } }
    Rectangle { id: l1; anchors.top: mode.bottom; width: parent.width; height: 1; color: T.line }
    Item { id: inst; anchors { top: l1.bottom; left: parent.left; right: parent.right } height: 124
        Compass { id: comp; x: 12; y: 10; hdg: v.d.hdg ?? -1; brg: v.d.brg ?? -1; tint: v.drone.color
            Tip { text: "Where the drone points. The light arrow on the rim is the way back to the base" } }
        Column { anchors { left: comp.right; leftMargin: 14; right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter } spacing: 10
            Row { spacing: 8; width: parent.width
                Icon { name: "sat"; color: T.state(v.d.gpsS); anchors.verticalCenter: parent.verticalCenter }
                Column { width: parent.width - 30
                    Label_ { text: v.d.gps || ""; color: T.state(v.d.gpsS); font.pixelSize: T.value; font.weight: Font.DemiBold; width: parent.width
                        Tip { text: "The GPS fix. RTK Fixed is the one the corrections are for; 3D means no corrections have arrived" } }
                    Label_ { text: v.d.sats || ""; color: v.d.satsS === "norm" ? T.dim : T.state(v.d.satsS); font.pixelSize: T.small; width: parent.width
                        Tip { text: "Satellites used and HDOP, how well they are spread. Under 10 satellites or over 2 HDOP is a warning" } } } }
            Row { spacing: 8; width: parent.width
                Icon { name: "batt"; level: v.d.pct > 0 ? v.d.pct / 100 : 0; color: T.state(v.d.batS); anchors.verticalCenter: parent.verticalCenter }
                Column { width: parent.width - 30
                    Label_ { text: v.d.bat || ""; color: T.state(v.d.batS); font.pixelSize: T.value; font.weight: Font.DemiBold; width: parent.width
                        Tip { text: "Battery voltage, and what the drone makes of it. Low and critical are set in Setup, Warnings" } }
                    Label_ { text: v.d.batd || ""; color: v.d.batdS === "norm" ? T.dim : T.faint; font.pixelSize: T.small; width: parent.width
                        Tip { text: "Current the drone is drawing now" } } } } } }
    Rectangle { id: l2; anchors.top: inst.bottom; width: parent.width; height: 1; color: T.line }
    Grid { id: vals; anchors { top: l2.bottom; topMargin: 6; left: parent.left; leftMargin: 14; right: parent.right } columns: 3
        Repeater { model: [["Height", "alt", "Metres above the place it took off from, as the drone reckons it"],
                           ["Speed", "speed", "Speed over the ground"],
                           ["Climb", "climb", "How fast it is going up (+) or coming down (−)"],
                           ["To base", "base", "Distance from the RTK base station on the ground"],
                           ["Nearest", "near", "Distance to the nearest other drone, and which one it is"],
                           ["Loss (10 s)", "loss", "Share of this drone's telemetry missing from the last ten seconds, counted here from the gaps in the message numbers"],
                           ["Flight time", "flight", "How long it has been armed, counted from the first arming of this connection"],
                           ["Arms", "arms", "How often it has been armed since this dashboard connected"]]
            Item { required property var modelData; width: vals.width / 3; height: 42
                Label_ { text: modelData[0]; color: T.dim; font.pixelSize: T.small; height: 16 }
                Label_ { y: 16; text: v.d[modelData[1]] || ""; color: T.state(v.d[modelData[1] + "S"]); font.pixelSize: T.head; height: 22; width: parent.width - 4 }
                Tip { text: modelData[2] } } } }
    Label_ { anchors { left: parent.left; leftMargin: 14; right: parent.right; rightMargin: 8; bottom: parent.bottom; bottomMargin: 8 } text: v.d.pos || ""; color: v.d.posS === "norm" ? T.dim : T.faint; font.pixelSize: T.small
        Tip { text: "Where the drone says it is: latitude and longitude" } }
}
