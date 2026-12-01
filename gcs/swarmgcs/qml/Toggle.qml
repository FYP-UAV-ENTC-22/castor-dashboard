import QtQuick
import QtQuick.Controls.Basic
import "."
Switch {
    id: s
    implicitHeight: 24; implicitWidth: 44; padding: 0
    indicator: Rectangle { width: 40; height: 20; radius: 10; y: 2; color: s.checked ? T.primary : "#4a4a4a"; opacity: s.enabled ? 1 : .45
        border.width: s.visualFocus ? 1 : 0; border.color: T.text
        Rectangle { width: 16; height: 16; radius: 8; y: 2; x: s.checked ? 22 : 2; color: s.checked ? "#101010" : T.dim } }
    contentItem: Item {}
}
