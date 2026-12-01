import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import "."
ApplicationWindow {
    id: w
    property int page: 0
    readonly property var t: gcs.top
    visible: true; width: 1360; height: 820; minimumWidth: 1160; minimumHeight: 740
    title: "Castor Ground"; color: T.window
    header: Rectangle { height: 50; color: T.toolbar
        Rectangle { id: st; height: parent.height; width: Math.max(230, stx.width + 36); color: T.bar(w.t.status.state)
            Label_ { id: stx; x: 18; height: parent.height; text: w.t.status.text; font.pixelSize: 18; font.weight: Font.DemiBold; width: Math.min(implicitWidth, 520) }
            MouseArea { anchors.fill: parent; onClicked: w.page = 0 } }
        Row { anchors { right: parent.right; rightMargin: 10 } height: parent.height; spacing: 2
            Indicator { icon: "fly"; title: "Drones"; text: (w.t.n || 0) + " connected"; state_: w.t.n ? "norm" : "off"
                rows: [0, 1, 2, 3].map(i => [gcs.drones[i].d.name, gcs.drones[i].d.seen ? gcs.drones[i].d.mode + ", " + gcs.drones[i].d.gps : "No link"]) }
            Indicator { icon: "base"; title: "Base station"; text: w.t.base.state === "good" ? "Base" : w.t.base.on ? "Waiting" : "Off"; state_: w.t.base.state
                rows: [["Status", w.t.base.text], ["Position", w.t.rtcm.pos]]; action: w.t.base.on ? "Disconnect" : "Connect"; onAct: gcs.toggle("base") }
            Indicator { icon: "radio"; title: "Base radio"; text: w.t.radio.state === "good" ? (w.t.radio.text || "").replace("/dev/", "").slice(-14) : w.t.radio.on ? "Waiting" : "Off"; state_: w.t.radio.state
                rows: [["Status", w.t.radio.text], ["Free buffer", w.t.radio.txbuf]]; action: w.t.radio.on ? "Disconnect" : "Connect"; onAct: gcs.toggle("radio") }
            Indicator { icon: "corr"; title: "Corrections"; text: w.t.rtcm.state === "good" ? w.t.rtcm.bps + "   " + w.t.rtcm.age : w.t.rtcm.note || w.t.rtcm.text || "--"; state_: w.t.rtcm.state
                rows: [["From base", w.t.rtcm.bps], ["Sent to radio", w.t.rtcm.wire], ["Last from base", w.t.rtcm.age], ["Last sent", w.t.rtcm.txage], ["Delay, worst", w.t.rtcm.latmax]]; action: "Details"; onAct: w.page = 1 }
            Item { width: 42; height: parent.height
                Rectangle { anchors { fill: parent; topMargin: 6; bottomMargin: 6 } radius: 3; color: mm.containsMouse ? "#22ffffff" : "transparent" }
                Icon { anchors.centerIn: parent; name: gcs.muted || gcs.conf.voice_level === 0 ? "mute" : "voice"; color: gcs.muted ? T.state("warn") : gcs.conf.voice_level === 0 ? T.faint : T.text }
                MouseArea { id: mm; anchors.fill: parent; hoverEnabled: true; onClicked: gcs.muted = !gcs.muted } }
            Item { width: 8; height: 1 }
            Btn { anchors.verticalCenter: parent.verticalCenter; width: 112; primary: !w.t.anyOn; text: w.t.anyOn ? "Disconnect" : "Connect"; onClicked: gcs.connectAll() } } }
    Rectangle { id: rail; width: 76; height: parent.height; color: T.toolbar
        Column { y: 8; width: parent.width; spacing: 4
            Repeater { model: [["fly", "Fly"], ["corr", "RTK"], ["setup", "Setup"], ["fleet", "Fleet"]]
                Rectangle { required property var modelData; required property int index; x: 8; width: 60; height: 58; radius: 4; color: w.page === index ? T.button : rm.containsMouse ? T.panel : "transparent"
                    Icon { anchors.horizontalCenter: parent.horizontalCenter; y: 8; width: 24; height: 24; name: modelData[0]; color: w.page === index ? T.text : T.dim }
                    Label_ { anchors.horizontalCenter: parent.horizontalCenter; y: 35; text: modelData[1]; font.pixelSize: 12; color: w.page === index ? T.text : T.dim }
                    MouseArea { id: rm; anchors.fill: parent; hoverEnabled: true; onClicked: w.page = index } } } } }
    StackLayout { anchors { left: rail.right; right: parent.right; top: parent.top; bottom: parent.bottom } currentIndex: w.page
        Fly {} Corrections {} Setup {} Fleet {} }
}
