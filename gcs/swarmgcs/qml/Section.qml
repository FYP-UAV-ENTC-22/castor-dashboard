import QtQuick
import QtQuick.Layouts
import "."
ColumnLayout {
    id: s
    property string title
    default property alias content: inner.data
    spacing: 6
    Layout.fillWidth: true
    Label_ { text: s.title; font.weight: Font.DemiBold; font.pixelSize: T.head }
    Rectangle { Layout.fillWidth: true; color: "transparent"; border.color: T.line; radius: 3; implicitHeight: inner.implicitHeight + 16
        ColumnLayout { id: inner; anchors { fill: parent; margins: 8; leftMargin: 12; rightMargin: 12 } spacing: 0 } }
}
