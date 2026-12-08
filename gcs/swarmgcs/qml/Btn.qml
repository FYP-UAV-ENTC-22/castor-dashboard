import QtQuick
import QtQuick.Controls.Basic
import "."
Button {
    id: b
    property bool primary: false
    property string tip                 // one line of help, while the mouse rests on it
    implicitHeight: T.control; leftPadding: 12; rightPadding: 12
    ToolTip.text: b.tip; ToolTip.visible: b.tip !== "" && b.hovered; ToolTip.delay: T.tipWait
    contentItem: Text { text: b.text; font.pixelSize: T.body; color: !b.enabled ? T.dim : b.primary ? "#101010" : T.text; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    background: Rectangle { radius: 3; color: b.primary ? (b.hovered ? "#a3c6d0" : T.primary) : b.down || b.hovered ? T.buttonHi : T.button; opacity: b.enabled ? 1 : .5
        border.width: b.visualFocus ? 1 : 0; border.color: T.text }
}
