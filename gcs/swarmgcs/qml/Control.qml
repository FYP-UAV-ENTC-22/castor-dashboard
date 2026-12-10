import QtQuick
import QtQuick.Layouts
import "."
// Control panel, the first page: the team's mission, each drone's pose link to the payload as the
// payload's ESP reports it over LoRa (lora.py), and the RAPTOR figure 8.
Item {
    readonly property var c: gcs.ctrl
    property string note: ""                    // what the last button did, or why it could not
    property string noteState: ""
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
    function ran(why) { note = why || "Sent"; noteState = why ? "bad" : "good" }
    ColumnLayout { anchors { left: parent.left; top: parent.top; margins: 8 } spacing: 8
        // The team's mission. The buttons send /team/command and /team/goal through the payload's
        // radio, which today means a simulator: the real payload ESP32-S3 carries the RAPTOR
        // switch frame and nothing else, so gcs.teamWhy turns the panel off for Real hardware.
        // This page never arms or flies a real aircraft.
        Rectangle { Layout.preferredWidth: Math.min(maxW, Math.max(600, mhead.implicitWidth)) + 24
            implicitHeight: mcol.implicitHeight + 16; color: T.panel; radius: 3; border.color: T.line
            ColumnLayout { id: mcol; anchors { fill: parent; margins: 8; leftMargin: 12; rightMargin: 12 } spacing: 6
                readonly property bool go: gcs.teamWhy === ""
                RowLayout { id: mhead; Layout.fillWidth: true; spacing: 8
                    Label_ { text: "Team"; font.pixelSize: T.head; font.weight: Font.DemiBold }
                    Label_ { text: gcs.top.source === "sim" ? "Simulator" : "Real hardware"; color: T.dim; font.pixelSize: T.small }
                    Label_ { Layout.fillWidth: true; Layout.minimumWidth: 0; text: note; color: noteState ? T.state(noteState) : T.dim; font.pixelSize: T.small } }
                Label_ { visible: !mcol.go; Layout.fillWidth: true; Layout.minimumWidth: 0; wrapMode: Text.WordWrap
                    text: gcs.teamWhy; color: T.dim; font.pixelSize: T.small }
                Rectangle { Layout.fillWidth: true; height: 1; color: T.line }
                RowLayout { Layout.fillWidth: true; spacing: 6
                    Btn { text: "Preflight"; Layout.preferredWidth: 92; enabled: mcol.go
                        tip: "IDLE to PREFLIGHT: the supervisor's checks, before anything is armed"
                        onClicked: ran(gcs.teamCommand("preflight")) }
                    // Take off and Land ask once more, as everything that moves a vehicle does here.
                    ConfirmBtn { label: "Take off"; Layout.preferredWidth: 92; enabled: mcol.go; primary: true
                        tip: "Arm, climb to the take-off height, then hand over to RAPTOR. Every drone"
                        onConfirmed: ran(gcs.teamCommand("takeoff")) }
                    ConfirmBtn { label: "Land"; Layout.preferredWidth: 92; enabled: mcol.go
                        tip: "Stop the policy and land. Every drone"
                        onConfirmed: ran(gcs.teamCommand("land")) }
                    Btn { text: "Abort"; Layout.preferredWidth: 92; enabled: mcol.go
                        tip: "PREFLIGHT or READY back to IDLE. It does not stop a drone that is already flying"
                        onClicked: ran(gcs.teamCommand("abort")) }
                    Btn { text: "Reset"; Layout.preferredWidth: 92; enabled: mcol.go
                        tip: "Clear a latched EMERGENCY, once every vehicle is disarmed"
                        onClicked: ran(gcs.teamCommand("reset")) }
                    Item { Layout.fillWidth: true; Layout.minimumWidth: 0 } }
                Rectangle { Layout.fillWidth: true; height: 1; color: T.line }
                RowLayout { Layout.fillWidth: true; spacing: 6
                    Label_ { text: "Payload goal"; color: T.dim; Layout.preferredWidth: 84 }
                    Label_ { text: "x"; color: T.dim; font.pixelSize: T.small }
                    Field { id: gx; Layout.preferredWidth: 60; implicitWidth: 60; text: "0.0"; enabled: mcol.go; tip: "East of the datum, metres" }
                    Label_ { text: "y"; color: T.dim; font.pixelSize: T.small }
                    Field { id: gy; Layout.preferredWidth: 60; implicitWidth: 60; text: "0.0"; enabled: mcol.go; tip: "North of the datum, metres" }
                    Label_ { text: "z"; color: T.dim; font.pixelSize: T.small }
                    Field { id: gz; Layout.preferredWidth: 60; implicitWidth: 60; text: "1.0"; enabled: mcol.go; tip: "Above the datum, metres. The policy was trained for 0.5 m to 1.5 m" }
                    Label_ { text: "yaw"; color: T.dim; font.pixelSize: T.small }
                    Field { id: gyaw; Layout.preferredWidth: 60; implicitWidth: 60; text: "0"; enabled: mcol.go; tip: "Payload heading, degrees" }
                    Btn { text: "Send goal"; Layout.preferredWidth: 92; enabled: mcol.go
                        tip: "The payload's goal in the world frame. It is taken only once the team is READY, with the payload lifted"
                        onClicked: ran(gcs.teamGoal(parseFloat(gx.text), parseFloat(gy.text), parseFloat(gz.text), parseFloat(gyaw.text))) }
                    Item { Layout.fillWidth: true; Layout.minimumWidth: 0 } }
                Label_ { visible: c.teamQueued > 0; Layout.fillWidth: true; Layout.minimumWidth: 0; color: T.dim; font.pixelSize: T.small
                    text: c.teamQueued + " command frame(s) waiting for the payload's listening window" } } }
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
