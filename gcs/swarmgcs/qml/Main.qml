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
    header: Rectangle { height: 44; color: T.toolbar
        Rectangle { id: st; function labelClicked() { w.page = 0 } height: parent.height; width: Math.max(230, stx.width + 36); color: T.bar(w.t.status.state)
            MouseArea { anchors.fill: parent; onClicked: w.page = 0 }
            Label_ { id: stx; x: 18; height: parent.height; text: w.t.status.text; font.pixelSize: T.title; font.weight: Font.DemiBold; width: Math.min(implicitWidth, 420) } }
        Row { anchors { right: parent.right; rightMargin: 10 } height: parent.height; spacing: 2
            Indicator { readonly property var n: gcs.wifi; icon: n.kind === "" || n.kind.indexOf("Wi-Fi") >= 0 ? "wifi" : "wired"; title: "This laptop's network to the Pis"
                text: n.ssid ? n.ssid + "  " + n.signal : n.ip ? n.kind : n.chosen ? n.chosen + " not connected" : "No network"; state_: n.state
                rows: [["Interface", n.dev ? n.dev + (n.kind ? ", " + n.kind : ", not there") : ""], ["Network", n.ssid], ["Signal", n.signal], ["This laptop's address", n.ip]]
                ask: "Reach the Pis through"; chosen: n.chosen; onChose: dev => gcs.setInterface(dev)
                choices: [{ value: "", text: "Automatic", note: "whichever the laptop's routes lead through" }].concat(
                    n.all.concat(n.chosen && !n.all.some(x => x.dev === n.chosen) ? [{ dev: n.chosen, kind: "", ssid: "", ip: "" }] : []).map(x => ({ value: x.dev, off: !x.ip,
                        text: x.ssid || (x.ip ? x.kind : x.kind ? "Not connected" : "Not plugged in"), note: x.dev + (x.kind ? ", " + x.kind : "") + (x.ip ? ", " + x.ip : "") }))) }
            Indicator { readonly property int on: gcs.fleet.filter(x => x.ms !== undefined).length
                icon: "fleet"; title: "Pis"; text: on + " of " + gcs.fleet.length; state_: gcs.fleet.some(x => x.state === "bad") ? "bad" : on ? "norm" : "off"
                rows: gcs.fleet.map(x => [x.title, x.status + (x.ms !== undefined && x.stack ? ", " + x.stack : "")]); action: "Open the Fleet page"; onAct: w.page = 3 }
            Item { width: 34; height: parent.height
                Rectangle { anchors { fill: parent; topMargin: 5; bottomMargin: 5 } radius: 3; color: rf.containsMouse ? "#22ffffff" : "transparent" }
                Icon { anchors.centerIn: parent; width: 18; height: 18; name: "refresh"; color: rf.containsMouse ? T.text : T.dim }
                MouseArea { id: rf; anchors.fill: parent; hoverEnabled: true; onClicked: { gcs.fleetConnect(""); gcs.fleetRefresh() } }
                ToolTip.visible: rf.containsMouse; ToolTip.delay: 600; ToolTip.text: "Look for every Pi again" }
            Rectangle { width: 1; height: 22; anchors.verticalCenter: parent.verticalCenter; color: T.line }
            Indicator { icon: "fly"; title: "Drones"; text: (w.t.n || 0) + " connected"; state_: w.t.n ? "norm" : "off"
                rows: [0, 1, 2, 3].map(i => [gcs.drones[i].d.name, gcs.drones[i].d.seen ? gcs.drones[i].d.mode + ", " + gcs.drones[i].d.gps : "No link"]) }
            Indicator { icon: "base"; title: "Base station"; text: w.t.base.state === "good" ? "Base" : w.t.base.on ? "Waiting" : "Off"; state_: w.t.base.state
                rows: [["Status", w.t.base.text], ["Position", w.t.rtcm.pos]]; action: w.t.base.on ? "Disconnect" : "Connect"; onAct: gcs.toggle("base") }
            Indicator { icon: "radio"; title: "Base radio"; text: w.t.radio.state === "good" ? (w.t.radio.text || "").replace("/dev/", "").slice(-14) : w.t.radio.on ? "Waiting" : "Off"; state_: w.t.radio.state
                rows: [["Status", w.t.radio.text], ["Free buffer", w.t.radio.txbuf]]; action: w.t.radio.on ? "Disconnect" : "Connect"; onAct: gcs.toggle("radio") }
            Indicator { icon: "corr"; title: "Corrections"; text: w.t.rtcm.state === "good" ? w.t.rtcm.bps + "   " + w.t.rtcm.age : w.t.rtcm.note || w.t.rtcm.text || "--"; state_: w.t.rtcm.state
                rows: [["From base", w.t.rtcm.bps], ["Sent to radio", w.t.rtcm.wire], ["Last from base", w.t.rtcm.age], ["Last sent", w.t.rtcm.txage], ["Delay, worst", w.t.rtcm.latmax]]; action: "Details"; onAct: w.page = 1 }
            Item { width: 42; height: parent.height
                Rectangle { anchors { fill: parent; topMargin: 5; bottomMargin: 5 } radius: 3; color: mm.containsMouse ? "#22ffffff" : "transparent" }
                Icon { anchors.centerIn: parent; name: gcs.muted || gcs.conf.voice_level === 0 ? "mute" : "voice"; color: gcs.muted ? T.state("warn") : gcs.conf.voice_level === 0 ? T.faint : T.text }
                MouseArea { id: mm; anchors.fill: parent; hoverEnabled: true; onClicked: gcs.muted = !gcs.muted } }
            Item { width: 8; height: 1 }
            Btn { anchors.verticalCenter: parent.verticalCenter; width: 100; primary: !w.t.anyOn; text: w.t.anyOn ? "Disconnect" : "Connect"; onClicked: gcs.connectAll() } } }
    Rectangle { id: rail; width: 76; height: parent.height; color: T.toolbar
        Column { y: 8; width: parent.width; spacing: 4
            Repeater { model: [["fly", "Fly"], ["corr", "RTK"], ["setup", "Setup"], ["fleet", "Fleet"], ["term", "Terminal"], ["ctrl", "Control"], ["desk", "Desktop"], ["qgc", "QGC"]]
                Rectangle { required property var modelData; required property int index; x: 8; width: 60; height: 54; radius: 4; color: w.page === index ? T.button : rm.containsMouse ? T.panel : "transparent"
                    Icon { anchors.horizontalCenter: parent.horizontalCenter; y: 8; width: 24; height: 24; name: modelData[0]; color: w.page === index ? T.text : T.dim }
                    Label_ { anchors.horizontalCenter: parent.horizontalCenter; y: 33; text: modelData[1]; font.pixelSize: T.small; color: w.page === index ? T.text : T.dim }
                    MouseArea { id: rm; anchors.fill: parent; hoverEnabled: true; onClicked: w.page = index } } } } }
    StackLayout { anchors { left: rail.right; right: parent.right; top: parent.top; bottom: parent.bottom } currentIndex: w.page
        Fly {} Corrections {} Setup {} Fleet {} Terminal { id: term } Control {} Desktop { id: desk } Qgc {} }
    Connections { target: gcs; function onTermShown(i) { w.page = 4; term.show(i) } function onDeskShown() { w.page = desk.StackLayout.index } }
}
