import QtQuick
import QtQuick.Layouts
import "."
Item {
    id: r
    property string label
    property string note
    property bool last: false
    default property alias content: slot.data
    Layout.fillWidth: true
    implicitHeight: note ? 50 : 40
    Column { anchors { left: parent.left; verticalCenter: parent.verticalCenter } spacing: 1
        Label_ { text: r.label }
        Label_ { text: r.note; visible: r.note; color: T.dim; font.pixelSize: T.small } }
    Row { id: slot; anchors { right: parent.right; verticalCenter: parent.verticalCenter } spacing: 8 }
    Rectangle { visible: !r.last; anchors { bottom: parent.bottom; left: parent.left; right: parent.right } height: 1; color: T.line }
}
