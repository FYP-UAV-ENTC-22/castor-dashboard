import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import "."
// QGroundControl itself, in this window (qgcwin.py). What it may send to the drones is decided here, not in it.
Item {
    id: p
    readonly property var q: gcs.qgc
    readonly property int may: gcs.conf.qgc
    function begin() { if (p.visible && box.width > 100 && p.q.state === "off" && p.q.text === "") p.q.start(box.width, box.height) }
    onVisibleChanged: if (visible) Qt.callLater(begin)
    ColumnLayout { anchors { fill: parent; margins: 8 } spacing: 8
        RowLayout { Layout.fillWidth: true; Layout.maximumHeight: T.control; spacing: 8
            Label_ { text: "It may send to the drones"
                Tip { text: "What this dashboard lets QGroundControl pass on to the drones. Arming, flight modes, take-off and mission changes never pass, whatever is chosen here" } }
            FactCombo { key: "qgc"; implicitWidth: 250; enabled: gcs.conf.mirror === true; popup.popupType: Popup.Window; model: gcs.qgcMay
                tip: "The same setting as in Setup, QGroundControl. It holds for any QGroundControl on this computer, not only this page" }
            Label_ { Layout.fillWidth: true; font.pixelSize: T.small; color: !gcs.conf.mirror || p.may === 3 ? T.state("warn") : T.dim
                text: !gcs.conf.mirror ? "It gets no telemetry" : p.may === 0 ? "It only looks: no parameters, no settings of the drones" : gcs.top.params ? "Parameters loaded: " + gcs.top.params : "Parameters load over the radio, this takes minutes the first time" }
            Btn { visible: !gcs.conf.mirror; text: "Give it the telemetry"; onClicked: gcs.saveCfg({ mirror: true })
                tip: "Copy every drone's telemetry to a UDP port on this computer, which is where QGroundControl listens" }
            ConfirmBtn { visible: p.q.state === "on"; label: "Close it"; ask: "Close QGroundControl?"; onConfirmed: p.q.stop()
                tip: "Stop QGroundControl. The corrections and the telemetry of this dashboard carry on" } }
        Rectangle { id: box; Layout.fillWidth: true; Layout.fillHeight: true; color: T.toolbar; radius: 3
            onWidthChanged: Qt.callLater(p.begin)
            Loader { anchors.fill: parent; active: p.q.window !== null; sourceComponent: WindowContainer { window: p.q.window } }
            Column { visible: p.q.state !== "on"; anchors.centerIn: parent; spacing: 12; width: Math.min(parent.width - 40, 520)
                Label_ { width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap; color: T.dim; text: p.q.text || "QGroundControl is not running" }
                Btn { anchors.horizontalCenter: parent.horizontalCenter; visible: p.q.state === "off"; primary: true; text: "Start QGroundControl"
                    tip: "Start it as a program of its own and put its window in here. Its settings and maps are kept apart from any other QGroundControl on this computer"
                    onClicked: p.q.start(box.width, box.height) } } } }
}
