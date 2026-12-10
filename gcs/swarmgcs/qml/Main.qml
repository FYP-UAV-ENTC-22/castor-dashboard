import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import "."
ApplicationWindow {
    id: w
    property int page: 0
    readonly property var t: gcs.top
    // One place decides the order of the pages. The rail's Repeater, the StackLayout under it and
    // these numbers must stay in step, and so must the page numbers in tests/ (they set "page").
    // Control is first because it is the page a flight is run from; Setup is last because it is
    // opened once a day.
    readonly property var pg: ({ ctrl: 0, fly: 1, corr: 2, fleet: 3, term: 4, desk: 5, qgc: 6, setup: 7 })
    visible: true; width: 1500; height: 820; minimumWidth: 1280; minimumHeight: 740
    title: "Castor Ground"; color: T.window
    header: Rectangle { height: 44; color: T.toolbar
        Rectangle { id: st; function labelClicked() { w.page = w.pg.fly } height: parent.height; width: Math.max(230, stx.width + 36); color: T.bar(w.t.status.state)
            MouseArea { anchors.fill: parent; onClicked: w.page = w.pg.fly }
            Label_ { id: stx; x: 18; height: parent.height; text: w.t.status.text; font.pixelSize: T.title; font.weight: Font.DemiBold; width: Math.min(implicitWidth, 420) }
            Tip { text: "The worst of the drones and the links right now. Click for the Fly page" } }
        Row { anchors { right: parent.right; rightMargin: 10 } height: parent.height; spacing: 2
            Indicator { readonly property var n: gcs.wifi; icon: n.kind === "" || n.kind.indexOf("Wi-Fi") >= 0 ? "wifi" : "wired"; title: "This laptop's network to the Pis"
                tip: "The network this laptop reaches the Pis through. Click to see it or choose another"
                text: n.ssid ? n.ssid + "  " + n.signal : n.ip ? n.kind : n.chosen ? n.chosen + " not connected" : "No network"; state_: n.state
                rows: [["Interface", n.dev ? n.dev + (n.kind ? ", " + n.kind : ", not there") : ""], ["Network", n.ssid], ["Signal", n.signal], ["This laptop's address", n.ip]]
                    .concat(n.note ? [["Wi-Fi button", n.note]] : [])
                ask: "Reach the Pis through"; chosen: n.chosen; onChose: dev => gcs.setInterface(dev)
                choices: [{ value: "", text: "Automatic", note: "whichever the laptop's routes lead through" }].concat(
                    n.all.concat(n.chosen && !n.all.some(x => x.dev === n.chosen) ? [{ dev: n.chosen, kind: "", ssid: "", ip: "" }] : []).map(x => ({ value: x.dev, off: !x.ip,
                        text: x.ssid || (x.ip ? x.kind : x.kind ? "Not connected" : "Not plugged in"), note: x.dev + (x.kind ? ", " + x.kind : "") + (x.ip ? ", " + x.ip : "") })))
                // Wi-Fi has its own button, right under the list it belongs to: Connect and Disconnect
                // leave it alone, because the Pis, the terminals, the desktops and a deploy need it,
                // and it has to be up before a simulator on another computer can be reached at all.
                action: n.ip ? "Disconnect " + (n.dev || "") : "Connect " + (n.dev || "this interface"); onAct: gcs.wifiToggle()
                // Two dropdowns, no page of their own: which saved network the base station is
                // reached on, and which one the drones are on. Only saved profiles are listed, so
                // no Wi-Fi password is ever asked for or kept. With two adapters both are up at
                // once, each on an adapter that had no address.
                readonly property var saved: [{ value: "", text: "Leave alone" }].concat(
                    (n.saved || []).map(s => ({ value: s, text: s })))
                picks: [{ key: "drones", ask: "Network for the drones", chosen: gcs.conf.wifi_drones, choices: saved,
                          tip: "The payload's access point: the Pis, the terminals, the desktops and a deploy go over it" },
                        { key: "base", ask: "Network for the base station", chosen: gcs.conf.wifi_base, choices: saved,
                          tip: "The network the RTK base station is reached on, and a simulator on another computer" }]
                onPicked: (key, value) => gcs.setWifiFor(key, value) }
            Indicator { readonly property int on: gcs.fleet.filter(x => x.ms !== undefined).length
                icon: "fleet"; title: "Pis"; text: on + " of " + gcs.fleet.length; state_: gcs.fleet.some(x => x.state === "bad") ? "bad" : on ? "norm" : "off"
                tip: "Pis of the list that answer over SSH. Click for each one's state"
                rows: gcs.fleet.map(x => [x.title, x.status + (x.ms !== undefined && x.stack ? ", " + x.stack : "")]); action: "Open the Fleet page"; onAct: w.page = w.pg.fleet }
            Item { width: 34; height: parent.height
                Rectangle { anchors { fill: parent; topMargin: 5; bottomMargin: 5 } radius: 3; color: rf.containsMouse ? "#22ffffff" : "transparent" }
                Icon { anchors.centerIn: parent; width: 18; height: 18; name: "refresh"; color: rf.containsMouse ? T.text : T.dim }
                MouseArea { id: rf; anchors.fill: parent; hoverEnabled: true; onClicked: { gcs.fleetConnect(""); gcs.fleetRefresh() } }
                ToolTip.visible: rf.containsMouse; ToolTip.delay: T.tipWait; ToolTip.text: "Look for every Pi again" }
            Rectangle { width: 1; height: 22; anchors.verticalCenter: parent.verticalCenter; color: T.line }
            Indicator { icon: "fly"; title: "Drones"; text: (w.t.n || 0) + " connected"; state_: w.t.n ? "norm" : "off"
                tip: "Drones heard on the radio. Click for each one's mode and fix"
                rows: [0, 1, 2, 3].map(i => [gcs.drones[i].d.name, gcs.drones[i].d.seen ? gcs.drones[i].d.mode + ", " + gcs.drones[i].d.gps : "No link"]) }
            Indicator { icon: "base"; title: "Base station"; text: w.t.base.state === "good" ? "Base" : w.t.base.on ? "Waiting" : "Off"; state_: w.t.base.state
                tip: "The RTK base this laptop reads corrections from (NTRIP or a plain TCP server)"
                rows: [["Status", w.t.base.text], ["Position", w.t.rtcm.pos]]; action: w.t.base.on ? "Disconnect" : "Connect"; onAct: gcs.toggle("base") }
            // A USB radio shows its device; a simulator's (tcp://host:port) shows its host, which the tail would cut
            Indicator { icon: "radio"; title: "Base radio"; text: w.t.radio.state === "good" ? (p => p.startsWith("tcp://") ? p.slice(6).split(":")[0] : p.replace("/dev/", "").slice(-14))(w.t.radio.text || "") : w.t.radio.on ? "Waiting" : "Off"; state_: w.t.radio.state
                tip: "The telemetry radio on this laptop: every drone's telemetry and the corrections go through it"
                rows: [["Status", w.t.radio.text], ["Free buffer", w.t.radio.txbuf]]; action: w.t.radio.on ? "Disconnect" : "Connect"; onAct: gcs.toggle("radio") }
            Indicator { icon: "corr"; title: "Corrections"; text: w.t.rtcm.state === "good" ? w.t.rtcm.bps + "   " + w.t.rtcm.age : w.t.rtcm.note || w.t.rtcm.text || "--"; state_: w.t.rtcm.state
                tip: "RTCM corrections on their way from the base to the drones. Click for the rate and the delay"
                rows: [["From base", w.t.rtcm.bps], ["Sent to radio", w.t.rtcm.wire], ["Last from base", w.t.rtcm.age], ["Last sent", w.t.rtcm.txage], ["Delay, worst", w.t.rtcm.latmax]]; action: "Details"; onAct: w.page = w.pg.corr }
            Indicator { icon: "lora"; title: "Payload link over LoRa"
                tip: "The ground LoRa receiver on this laptop: the payload's own report of how each drone's pose link is doing"
                text: w.t.lora.state === "good" ? "Payload" : w.t.lora.on ? "Waiting" : "Off"; state_: w.t.lora.state
                rows: [["Status", w.t.lora.text], ["Receiver", w.t.lora.port]]
                action: w.t.lora.on ? "Disconnect" : "Connect"; onAct: gcs.toggle("lora") }
            Item { width: 42; height: parent.height
                Rectangle { anchors { fill: parent; topMargin: 5; bottomMargin: 5 } radius: 3; color: mm.containsMouse ? "#22ffffff" : "transparent" }
                Icon { anchors.centerIn: parent; name: gcs.muted || gcs.conf.voice_level === 0 ? "mute" : "voice"; color: gcs.muted ? T.state("warn") : gcs.conf.voice_level === 0 ? T.faint : T.text }
                MouseArea { id: mm; anchors.fill: parent; hoverEnabled: true; onClicked: gcs.muted = !gcs.muted }
                ToolTip.visible: mm.containsMouse; ToolTip.delay: T.tipWait
                ToolTip.text: gcs.conf.voice_level === 0 ? "Nothing is spoken: Setup, Voice" : gcs.muted ? "Speak the callouts again" : "Silence the callouts" }
            Item { width: 8; height: 1 }
            // Real hardware or a simulator, chosen before connecting: never both at once, so the
            // drones' state always comes from one place. Wi-Fi is not in the button beside it,
            // and the simulator is reached over it, so bring Wi-Fi up first.
            Combo { anchors.verticalCenter: parent.verticalCenter; implicitWidth: 126; enabled: !w.t.anyOn
                tip: w.t.anyOn ? "Disconnect first to change this"
                               : "Real hardware on this laptop, or a simulator's mock radio and LoRa receiver over the network (Setup, Simulator)"
                model: [{ value: "real", text: "Real" }, { value: "sim", text: "Simulator" }]
                currentIndex: w.t.source === "sim" ? 1 : 0
                onActivated: { gcs.setSource(currentValue); currentIndex = Qt.binding(() => w.t.source === "sim" ? 1 : 0) } }
            Item { width: 6; height: 1 }
            Btn { anchors.verticalCenter: parent.verticalCenter; width: 100; primary: !w.t.allOn; text: w.t.allOn ? "Disconnect" : "Connect"; onClicked: gcs.connectAll()
                tip: w.t.allOn ? "Let go of the base station, the radio and the LoRa receiver"
                               : "Connect the base station, the radio and the LoRa receiver. Whatever is already connected is left alone" } } }
    Rectangle { id: rail; width: 76; height: parent.height; color: T.toolbar
        Column { y: 8; width: parent.width; spacing: 4
            Repeater { model: [["ctrl", "Control", "Fly the team: take off, go to a goal, hold and land, the payload's link to each drone, and the RAPTOR figure 8"],
                               ["fly", "Fly", "Every drone's state, the messages and a top view of where they are"],
                               ["corr", "RTK", "The correction stream from the base, message by message"],
                               ["fleet", "Fleet", "The Pis: set them up, deploy a release, see their state and their logs"],
                               ["term", "Terminal", "A shell on a Pi, over SSH"],
                               ["desk", "Desktop", "A Pi's own desktop, over SSH"],
                               ["qgc", "QGC", "QGroundControl itself, in this window"],
                               ["setup", "Setup", "Base station, radio, the simulator, voice, warnings, the drones' names and this program"]]
                Rectangle { required property var modelData; required property int index; x: 8; width: 60; height: 54; radius: 4; color: w.page === index ? T.button : rm.containsMouse ? T.panel : "transparent"
                    Icon { anchors.horizontalCenter: parent.horizontalCenter; y: 8; width: 24; height: 24; name: modelData[0]; color: w.page === index ? T.text : T.dim }
                    Label_ { anchors.horizontalCenter: parent.horizontalCenter; y: 33; text: modelData[1]; font.pixelSize: T.small; color: w.page === index ? T.text : T.dim }
                    MouseArea { id: rm; anchors.fill: parent; hoverEnabled: true; onClicked: w.page = index }
                    ToolTip.visible: rm.containsMouse; ToolTip.delay: T.tipWait; ToolTip.text: modelData[2] } } } }
    StackLayout { anchors { left: rail.right; right: parent.right; top: parent.top; bottom: parent.bottom } currentIndex: w.page
        Control {} Fly {} Corrections {} Fleet {} Terminal { id: term } Desktop { id: desk } Qgc {} Setup {} }
    Connections { target: gcs; function onTermShown(i) { w.page = w.pg.term; term.show(i) } function onDeskShown() { w.page = desk.StackLayout.index } }
    // All help texts share one tooltip, so one place decides how it is shown: while QGroundControl's
    // own window is in this window (Qgc.qml) it covers everything drawn in the page, and only a
    // tooltip that is a window of its own is seen over it.
    Item { id: tips }
    Binding { target: tips.ToolTip.toolTip; property: "popupType"; restoreMode: Binding.RestoreNone
        value: gcs.qgc.window !== null ? Popup.Window : Popup.Item }
}
