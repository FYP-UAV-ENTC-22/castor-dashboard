import QtQuick
import QtQuick.Layouts
import "."
// Control panel. For now one small card: each drone's pose link to the payload, as the payload's
// ESP reports it over LoRa (lora.py). The space below is kept for what comes later.
Item {
    readonly property var c: gcs.ctrl
    readonly property var cols: [["Drone", 74], ["Link", 170], ["Wi-Fi", 70], ["Poses", 60], ["Delay p99", 80], ["Delay max", 80]]
    ColumnLayout { anchors { left: parent.left; top: parent.top; margins: 8 } spacing: 8
        Rectangle { Layout.preferredWidth: 600; implicitHeight: col.implicitHeight + 16; color: T.panel; radius: 3; border.color: T.line
            ColumnLayout { id: col; anchors { fill: parent; margins: 8; leftMargin: 12; rightMargin: 12 } spacing: 4
                RowLayout { Layout.fillWidth: true; spacing: 8
                    Label_ { text: "Payload link"; font.pixelSize: T.head; font.weight: Font.DemiBold }
                    Rectangle { width: 8; height: 8; radius: 4; color: T.state(c.state) }
                    Label_ { text: c.text; color: c.state === "off" ? T.dim : T.text; Layout.fillWidth: true }
                    Label_ { text: c.signal ? "LoRa " + c.signal + (c.age ? ", " + c.age : "") : c.port ? c.port : ""; color: T.dim; font.pixelSize: T.small } }
                Label_ { visible: c.stream !== ""; text: "Pose stream: " + c.stream + "    Flight controller: " + c.fc + "    ESP time: " + c.time; color: T.dim; font.pixelSize: T.small }
                Rectangle { Layout.fillWidth: true; height: 1; color: T.line; visible: c.drones.length > 0 }
                Row { visible: c.drones.length > 0; spacing: 0
                    Repeater { model: cols; Label_ { required property var modelData; width: modelData[1]; text: modelData[0]; color: T.dim; font.pixelSize: T.small } } }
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
                Label_ { visible: c.drones.length === 0 && c.state === "off"; text: "Plug in the ground LoRa receiver (firmware/lora_ground)."; color: T.dim; font.pixelSize: T.small } } } }
}
