import QtQuick
import QtQuick.Controls.Basic
import "."
TextField {
    id: f
    implicitHeight: 32; implicitWidth: 220; color: enabled ? T.text : T.dim; font.pixelSize: 14; selectByMouse: true; leftPadding: 8
    placeholderTextColor: T.faint
    background: Rectangle { color: f.enabled ? T.field : "#2c2c2c"; border.color: f.activeFocus ? T.primary : T.line; radius: 2 }
}
