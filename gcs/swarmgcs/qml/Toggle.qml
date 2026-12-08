import QtQuick
import QtQuick.Controls.Basic
import "."
Switch {
    id: s
    property string tip                 // one line of help, while the mouse rests on it
    implicitHeight: 24; implicitWidth: 44; padding: 0
    ToolTip.text: s.tip; ToolTip.visible: s.tip !== "" && s.hovered; ToolTip.delay: T.tipWait
    indicator: Rectangle { width: 40; height: 20; radius: 10; y: 2; color: s.checked ? T.primary : "#4a4a4a"; opacity: s.enabled ? 1 : .45
        border.width: s.visualFocus ? 1 : 0; border.color: T.text
        Rectangle { width: 16; height: 16; radius: 8; y: 2; x: s.checked ? 22 : 2; color: s.checked ? "#101010" : T.dim } }
    contentItem: Item {}
}
