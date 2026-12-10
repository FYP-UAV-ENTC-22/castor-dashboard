import QtQuick
import QtQuick.Layouts
import "."
// Control panel. For now one small card: each drone's pose link to the payload, as the payload's
// ESP reports it over LoRa (lora.py). The space below is kept for what comes later.
Item {
    readonly property var c: gcs.ctrl
    // The Link column is as wide as its longest text, and the card as wide as its widest line, up to
    // the page's width (then the text ends in "…").
    readonly property string longest: c.drones.reduce((a, d) => d.link.length > a.length ? d.link : a, "")
    TextMetrics { id: linkM; text: longest; font.pixelSize: T.body; font.features: { "tnum": 1 } }
    readonly property real maxW: width - 16 - 24      // the card's inside at most
    readonly property real linkW: Math.max(120, Math.min(maxW - 364, Math.max(170, Math.ceil(linkM.advanceWidth) + 14 + 16)))
    readonly property var cols: [["Drone", 74, "The drone, as the payload names it"],
                                 ["Link", linkW, "What the payload's ESP32 says about its pose stream to this drone"],
                                 ["Wi-Fi", 70, "Signal between the payload's access point and this drone's Pi"],
                                 ["Poses", 60, "Payload poses a second this drone is getting"],
                                 ["Delay p99", 80, "Delay of the pose on the way to this drone: all but the worst hundredth are under this"],
                                 ["Delay max", 80, "The worst delay of a pose on the way to this drone"]]
    readonly property real tableW: cols.reduce((a, k) => a + k[1], 0)
    ColumnLayout { anchors { left: parent.left; top: parent.top; margins: 8 } spacing: 8
        Rectangle { Layout.preferredWidth: Math.min(maxW, Math.max(600, tableW, head.implicitWidth, streamL.implicitWidth)) + 24; implicitHeight: col.implicitHeight + 16; color: T.panel; radius: 3; border.color: T.line
            ColumnLayout { id: col; anchors { fill: parent; margins: 8; leftMargin: 12; rightMargin: 12 } spacing: 4
                RowLayout { id: head; Layout.fillWidth: true; spacing: 8
                    Label_ { text: "Payload link"; font.pixelSize: T.head; font.weight: Font.DemiBold }
                    Rectangle { width: 8; height: 8; radius: 4; color: T.state(c.state) }
                    Label_ { text: c.text; color: c.state === "off" ? T.dim : T.text; Layout.fillWidth: true; Layout.minimumWidth: 0 }
                    Label_ { text: c.signal ? "LoRa " + c.signal + (c.age ? ", " + c.age : "") : c.port ? c.port : ""; color: T.dim; font.pixelSize: T.small; Layout.minimumWidth: 0; Layout.preferredWidth: implicitWidth } }
                Label_ { id: streamL; Layout.fillWidth: true; Layout.minimumWidth: 0; visible: c.stream !== ""; text: "Pose stream: " + c.stream + "    Flight controller: " + c.fc + "    ESP time: " + c.time; color: T.dim; font.pixelSize: T.small }
                Rectangle { Layout.fillWidth: true; height: 1; color: T.line; visible: c.drones.length > 0 }
                Row { visible: c.drones.length > 0; spacing: 0
                    Repeater { model: cols; Label_ { required property var modelData; width: modelData[1]; text: modelData[0]; color: T.dim; font.pixelSize: T.small
                        Tip { text: modelData[2] } } } }
                Repeater { model: c.drones
                    Row { required property var modelData; readonly property var d: modelData; spacing: 0; height: 22
                        readonly property color fade: d.state === "off" ? T.faint : T.text
                        Label_ { width: cols[0][1]; height: parent.height; text: d.name; color: fade; font.weight: Font.DemiBold }
                        Item { width: cols[1][1]; height: parent.height
                            Rectangle { y: (parent.height - 8) / 2; width: 8; height: 8; radius: 4; color: T.state(d.state) }
                            Label_ { x: 14; width: parent.width - 14; height: parent.height; text: d.link; color: fade } }
                        Label_ { width: cols[2][1]; height: parent.height; text: d.wifi || "--"; color: fade }
                        Label_ { width: cols[3][1]; height: parent.height; text: d.rate; color: d.rateS && d.state !== "off" ? T.state(d.rateS) : fade }
                        Label_ { width: cols[4][1]; height: parent.height; text: d.p99; color: d.p99S && d.state !== "off" ? T.state(d.p99S) : fade }
                        Label_ { width: cols[5][1]; height: parent.height; text: d.max; color: d.maxS && d.state !== "off" ? T.state(d.maxS) : fade } } }
                Label_ { visible: c.drones.length === 0 && !c.on; text: "Press Connect in the top bar. With Real it needs the ground LoRa receiver plugged in (firmware/lora_ground); with Simulator it connects to the mock receiver."; color: T.dim; font.pixelSize: T.small; Layout.fillWidth: true; Layout.minimumWidth: 0; wrapMode: Text.WordWrap }
                Label_ { visible: !!c.log; Layout.fillWidth: true; Layout.minimumWidth: 0; text: "Logging every frame to " + c.log; color: T.faint; font.pixelSize: T.small } } }
        // RAPTOR: one switch per drone. On: a drone that is flying in Position or Hold, 1.5 m up or more, flies a
        // figure 8 in RAPTOR around where it is, until switched off; off: back to the centre, then Position.
        // The RC mode switch takes over at any time (the drone then stops and is not tried again until off).
        Rectangle { Layout.fillWidth: true; Layout.preferredWidth: Math.min(maxW, Math.max(600, rhead.implicitWidth, rinfo.implicitWidth)) + 24; implicitHeight: rcol.implicitHeight + 16
            color: T.panel; radius: 3; border.color: T.line; visible: c.drones.length > 0
            ColumnLayout { id: rcol; anchors { fill: parent; margins: 8; leftMargin: 12; rightMargin: 12 } spacing: 4
                RowLayout { id: rhead; Layout.fillWidth: true; spacing: 8
                    Label_ { text: "RAPTOR figure 8"; font.pixelSize: T.head; font.weight: Font.DemiBold }
                    Label_ { text: c.raptorNote; color: T.state("warn"); Layout.fillWidth: true; Layout.minimumWidth: 0 } }
                Label_ { id: rinfo; Layout.fillWidth: true; Layout.minimumWidth: 0; color: T.dim; font.pixelSize: T.small
                    text: "4 x 2 m, 12 s a lap, around where the drone is. Needs Position or Hold and 1.5 m. The RC mode switch takes over at any time." }
                Rectangle { Layout.fillWidth: true; height: 1; color: T.line }
                Repeater { model: c.drones
                    RowLayout { required property var modelData; readonly property var d: modelData; Layout.fillWidth: true; spacing: 0; height: 28
                        Label_ { Layout.preferredWidth: cols[0][1]; text: d.name; font.weight: Font.DemiBold }
                        Item { Layout.preferredWidth: 60; implicitHeight: 28
                            Toggle { id: rsw; anchors.verticalCenter: parent.verticalCenter; checked: d.raptorOn === true
                                enabled: c.raptorReady || d.raptorOn === true      // off always works
                                tip: d.raptorOn === true ? "Back to the middle of the figure, then Position" : "Fly the figure 8 in RAPTOR around where this drone is. It needs Position or Hold and 1.5 m of height"
                                onToggled: { gcs.setRaptor(d.num, checked); checked = Qt.binding(() => d.raptorOn === true) } } }
                        Rectangle { width: 8; height: 8; radius: 4; color: T.state(d.raptorS) }
                        Label_ { Layout.leftMargin: 6; Layout.fillWidth: true; Layout.minimumWidth: 0; text: d.raptor || "--"
                            color: d.raptorS === "off" ? T.dim : T.text } } } } }
    }
}
