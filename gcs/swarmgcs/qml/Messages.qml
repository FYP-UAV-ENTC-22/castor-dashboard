import QtQuick
import QtQuick.Controls.Basic
import "."
Rectangle {
    id: m
    color: T.panel; border.color: T.line; radius: 4; clip: true
    Row { id: bar; x: 12; y: 6; height: 30; spacing: 2
        Label_ { text: "Messages"; font.weight: Font.DemiBold; height: 30; width: 82 }
        Repeater { model: [["All", ""], ["1", "D1"], ["2", "D2"], ["3", "D3"], ["4", "D4"], ["Ground", "GCS"]]
            Rectangle { required property var modelData; width: Math.max(28, tx.implicitWidth + 18); height: 26; y: 2; radius: 3; color: list.key === modelData[1] ? T.button : ma.containsMouse ? T.field : "transparent"
                Label_ { id: tx; anchors.centerIn: parent; text: modelData[0]; font.pixelSize: 13; color: list.key === modelData[1] ? T.text : T.dim }
                MouseArea { id: ma; anchors.fill: parent; hoverEnabled: true; onClicked: { list.key = modelData[1]; gcs.filterMsgs(modelData[1]); list.positionViewAtEnd() } } } } }
    Row { anchors { right: parent.right; rightMargin: 8; top: bar.top; topMargin: 1 } spacing: 6
        Field { id: mk; width: 150; implicitHeight: 28; placeholderText: "Note for the log"; onAccepted: b.clicked() }
        Btn { id: b; text: "Mark"; implicitHeight: 28; onClicked: { gcs.mark(mk.text); mk.clear() } } }
    ListView { id: list; property string key: ""; property bool follow: true
        anchors { top: bar.bottom; topMargin: 4; left: parent.left; right: parent.right; bottom: parent.bottom; bottomMargin: 4 } clip: true; model: gcs.messages
        onCountChanged: if (follow) Qt.callLater(positionViewAtEnd)
        onHeightChanged: if (follow) Qt.callLater(positionViewAtEnd)
        onMovementEnded: follow = atYEnd
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; onPressedChanged: if (!pressed) list.follow = list.atYEnd }
        boundsBehavior: Flickable.StopAtBounds
        delegate: Item { id: dl; required property string clock; required property string src; required property string sev; required property string state; required property string text; width: list.width; height: 23
            Rectangle { width: 3; height: 19; y: 2; x: 4; color: dl.state === "norm" ? "transparent" : T.state(dl.state) }
            Label_ { x: 14; height: 23; text: dl.clock; color: T.dim; font.pixelSize: 13 }
            Label_ { x: 80; height: 23; text: dl.src; color: T.dim; font.pixelSize: 13 }
            Label_ { x: 130; height: 23; width: list.width - 144; text: dl.text; color: dl.state === "norm" ? T.text : T.state(dl.state); font.pixelSize: 13; textFormat: Text.PlainText } } }
}
