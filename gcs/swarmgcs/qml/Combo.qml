import QtQuick
import QtQuick.Controls.Basic
import "."
ComboBox {
    id: c
    property string tip                 // one line of help, while the mouse rests on it
    implicitHeight: T.control; implicitWidth: 220; textRole: "text"; valueRole: "value"; font.pixelSize: T.body
    ToolTip.text: c.tip; ToolTip.visible: c.tip !== "" && c.hovered && !c.popup.visible; ToolTip.delay: T.tipWait
    contentItem: Text { leftPadding: 8; rightPadding: 24; text: c.displayText; color: T.text; font.pixelSize: T.body; verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight }
    background: Rectangle { color: T.button; radius: 3 }
    indicator: Text { x: c.width - 22; anchors.verticalCenter: parent.verticalCenter; text: "▾"; color: T.text }
    delegate: ItemDelegate { required property var modelData; required property int index; width: c.width; highlighted: c.highlightedIndex === index
        contentItem: Text { text: modelData.text; color: T.text; font.pixelSize: T.body; elide: Text.ElideRight }
        background: Rectangle { color: highlighted ? T.buttonHi : T.field } }
    popup.background: Rectangle { color: T.field; border.color: T.line }
}
