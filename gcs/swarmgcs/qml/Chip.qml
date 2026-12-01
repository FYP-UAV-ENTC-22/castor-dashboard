import QtQuick
import "."
Rectangle {
    id: c
    property string text
    property bool on: false
    signal clicked
    width: Math.max(28, tx.implicitWidth + 18); height: 26; y: 2; radius: 3
    color: c.on ? T.button : ma.containsMouse ? T.field : "transparent"
    Label_ { id: tx; anchors.centerIn: parent; text: c.text; font.pixelSize: 13; color: c.on ? T.text : T.dim }
    MouseArea { id: ma; anchors.fill: parent; hoverEnabled: true; onClicked: c.clicked() }
}
