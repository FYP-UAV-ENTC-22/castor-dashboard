import QtQuick
import QtQuick.Controls.Basic
import "."
TextField {
    id: f
    property string tip                 // one line of help, while the mouse rests on it
    implicitHeight: T.control; implicitWidth: 220; color: enabled ? T.text : T.dim; font.pixelSize: T.body; selectByMouse: true; leftPadding: 8
    ToolTip.text: f.tip; ToolTip.visible: f.tip !== "" && f.hovered && !f.activeFocus; ToolTip.delay: T.tipWait
    placeholderTextColor: T.faint
    background: Rectangle { color: f.enabled ? T.field : "#2c2c2c"; border.color: f.activeFocus ? T.primary : T.line; radius: 2 }
}
