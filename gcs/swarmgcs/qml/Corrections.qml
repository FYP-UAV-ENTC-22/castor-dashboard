import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import "."
ScrollView {
    id: v
    contentWidth: availableWidth
    readonly property var r: gcs.top.rtcm
    ColumnLayout { width: Math.min(v.availableWidth - 48, 900); x: (v.availableWidth - width) / 2; spacing: 18
        Item { height: 2 }
        Section { title: "Stream"
            Repeater { model: [["From base", "bps"], ["Sent to radio, with packet overhead", "wire"], ["Radio limit", "limit"], ["Last from base", "age"], ["Last sent to radio", "txage"], ["Delay in this program, typical", "lat"], ["Delay in this program, worst of last 200 packets", "latmax"], ["Waiting to send", "unsent"], ["Dropped as outdated", "dropped"], ["CRC errors", "crc"], ["Base position", "pos"]]
                SRow { required property var modelData; required property int index; label: modelData[0]; last: index === 10; implicitHeight: 32
                    Label_ { text: v.r[modelData[1]] || "--" } } } }
        Section { title: "Messages"
            Item { Layout.fillWidth: true; implicitHeight: 28
                Repeater { model: [["ID", 0], ["Type", 80], ["Size", 340], ["Rate", 440], ["Age", 540], ["Count", 640]]
                    Label_ { required property var modelData; x: modelData[1]; height: 28; text: modelData[0]; color: T.dim; font.pixelSize: T.small } }
                Label_ { anchors.right: parent.right; height: 28; text: "Send"; color: T.dim; font.pixelSize: T.small } }
            Label_ { visible: gcs.rtcmRows.length === 0; text: "No messages received yet"; color: T.faint; Layout.preferredHeight: 36 }
            Repeater { model: gcs.rtcmRows.length
                Item { id: rw; required property int index; readonly property var m: gcs.rtcmRows[index] || ({}); Layout.fillWidth: true; implicitHeight: 34
                    Rectangle { width: parent.width; height: 1; color: T.line }
                    Label_ { x: 0; height: 34; text: rw.m.id || "" }
                    Label_ { x: 80; height: 34; text: rw.m.name || ""; width: 250 }
                    Label_ { x: 340; height: 34; text: (rw.m.size || 0) + " B" }
                    Label_ { x: 440; height: 34; text: (rw.m.hz || "--") + " Hz" }
                    Label_ { x: 540; height: 34; text: rw.m.age || "" }
                    Label_ { x: 640; height: 34; text: rw.m.n || 0 }
                    Toggle { id: sw; anchors { right: parent.right; verticalCenter: parent.verticalCenter } checked: rw.m.sent === true; enabled: rw.m.lock !== true; onToggled: { gcs.sendId(rw.m.id, checked); sw.checked = Qt.binding(() => rw.m.sent === true) }
                        tip: rw.m.lock === true ? "The drones need this one: it is always sent" : "Pass this message on to the drones. Off saves room on the radio" } } } }
        Label_ { Layout.fillWidth: true; wrapMode: Text.WordWrap; color: T.dim; font.pixelSize: T.small; text: "Base position messages are always sent. Turn other messages off only if the rate is too high for the radio." }
        Item { height: 12 } }
}
