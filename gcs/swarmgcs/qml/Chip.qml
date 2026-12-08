import QtQuick
import QtQuick.Controls.Basic
import "."
Rectangle {
    id: c
    property string text
    property bool on: false
    property string tip                 // one line of help, while the mouse rests on it
    signal clicked
    width: Math.max(28, tx.implicitWidth + 18); height: 24; y: 3; radius: 3
    color: c.on ? T.button : ma.containsMouse ? T.field : "transparent"
    ToolTip.text: c.tip; ToolTip.visible: c.tip !== "" && ma.containsMouse; ToolTip.delay: T.tipWait
    Label_ { id: tx; anchors.centerIn: parent; text: c.text; font.pixelSize: T.small; color: c.on ? T.text : T.dim }
    MouseArea { id: ma; anchors.fill: parent; hoverEnabled: true; onClicked: c.clicked() }
}
