import QtQuick
import QtQuick.Controls.Basic
import "."
Rectangle {
    id: m
    color: T.panel; border.color: T.line; radius: 4; clip: true
    Row { id: bar; x: 12; y: 6; height: 30; spacing: 2
        Label_ { text: "Messages"; font.weight: Font.DemiBold; height: 30; width: 82 }
        Repeater { model: [["All", "", "Everything: the drones and this program"], ["1", "D1", "Only what drone 1 says"], ["2", "D2", "Only what drone 2 says"],
                           ["3", "D3", "Only what drone 3 says"], ["4", "D4", "Only what drone 4 says"], ["Ground", "GCS", "Only this program: links, corrections, your own notes"]]
            Rectangle { required property var modelData; width: Math.max(28, tx.implicitWidth + 18); height: 26; y: 2; radius: 3; color: list.key === modelData[1] ? T.button : ma.containsMouse ? T.field : "transparent"
                Label_ { id: tx; anchors.centerIn: parent; text: modelData[0]; font.pixelSize: T.small; color: list.key === modelData[1] ? T.text : T.dim }
                MouseArea { id: ma; anchors.fill: parent; hoverEnabled: true; onClicked: { list.key = modelData[1]; gcs.filterMsgs(modelData[1]); list.positionViewAtEnd() } }
                ToolTip.visible: ma.containsMouse; ToolTip.delay: T.tipWait; ToolTip.text: modelData[2] } } }
    Row { anchors { right: parent.right; rightMargin: 8; top: bar.top; topMargin: 1 } spacing: 6
        Field { id: mk; width: 150; placeholderText: "Note for the log"; onAccepted: b.clicked()
            tip: "A line of your own for the messages and the log file, to find a moment again later" }
        Btn { id: b; text: "Mark"; tip: "Write the note into the messages and the log file, with the time"; onClicked: { gcs.mark(mk.text); mk.clear() } }
        Btn { text: "Copy"; onClicked: gcs.copy(gcs.messagesText()); tip: "Copy every message shown here as text" } }
    ListView { id: list; property string key: ""; property bool follow: true
        anchors { top: bar.bottom; topMargin: 4; left: parent.left; right: parent.right; bottom: parent.bottom; bottomMargin: 4 } clip: true; model: gcs.messages
        onCountChanged: if (follow) Qt.callLater(positionViewAtEnd)
        onHeightChanged: if (follow) Qt.callLater(positionViewAtEnd)
        onContentYChanged: if (moving || bar_.pressed) follow = atYEnd
        ScrollBar.vertical: ScrollBar { id: bar_; policy: ScrollBar.AsNeeded }
        boundsBehavior: Flickable.StopAtBounds; acceptedButtons: Qt.NoButton      // wheel and bar: a drag selects text
        delegate: Item { id: dl; required property string clock; required property string src; required property string sev; required property string state; required property string text; width: list.width; height: 20
            Rectangle { width: 3; height: 16; y: 2; x: 4; color: dl.state === "norm" ? "transparent" : T.state(dl.state) }
            Label_ { x: 14; height: 20; text: dl.clock; color: T.dim; font.pixelSize: T.small }
            Label_ { x: 80; height: 20; text: dl.src; color: T.dim; font.pixelSize: T.small }
            Label_ { x: 130; height: 20; width: list.width - 144; text: dl.text; color: dl.state === "norm" ? T.text : T.state(dl.state); font.pixelSize: T.small } } }
}
