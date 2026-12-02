import QtQuick
import "."
// Underlined text that does something when clicked.
Text {
    id: t
    signal clicked
    color: ma.containsMouse ? T.text : T.primary; font.pixelSize: T.small; font.underline: true; verticalAlignment: Text.AlignVCenter
    MouseArea { id: ma; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: t.clicked() }
}
