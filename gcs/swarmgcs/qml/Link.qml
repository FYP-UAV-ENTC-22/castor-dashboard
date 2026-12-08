import QtQuick
import QtQuick.Controls.Basic
import "."
// Underlined text that does something when clicked.
Text {
    id: t
    property string tip                 // one line of help, while the mouse rests on it
    signal clicked
    color: ma.containsMouse ? T.text : T.primary; font.pixelSize: T.small; font.underline: true; verticalAlignment: Text.AlignVCenter
    ToolTip.text: t.tip; ToolTip.visible: t.tip !== "" && ma.containsMouse; ToolTip.delay: T.tipWait
    MouseArea { id: ma; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: t.clicked() }
}
