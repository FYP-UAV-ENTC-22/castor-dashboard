import QtQuick
import QtQuick.Controls.Basic
import "."
Item {
    id: i
    property string icon
    property string title
    property string text
    property string state_
    property var rows: []
    property string action: ""
    signal act
    width: r.implicitWidth + 20; height: parent ? parent.height : 50
    Rectangle { anchors { fill: parent; topMargin: 6; bottomMargin: 6 } radius: 3; color: ma.containsMouse || pop.visible ? "#22ffffff" : "transparent" }
    Row { id: r; anchors.centerIn: parent; spacing: 8
        Icon { name: i.icon; color: T.state(i.state_); anchors.verticalCenter: parent.verticalCenter }
        Label_ { text: i.text; visible: i.text !== ""; width: Math.min(implicitWidth, 150); anchors.verticalCenter: parent.verticalCenter } }
    MouseArea { id: ma; anchors.fill: parent; hoverEnabled: true; onClicked: pop.visible ? pop.close() : pop.open() }
    Popup { id: pop; y: i.height; x: Math.min(0, i.width - width); width: 340; padding: 14; closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
        background: Rectangle { color: T.panel; border.color: T.lineHi; radius: 4 }
        contentItem: Column { spacing: 8
            Label_ { text: i.title; font.pixelSize: 16; font.weight: Font.DemiBold }
            Rectangle { width: parent.width; height: 1; color: T.line }
            Repeater { model: i.rows
                Item { required property var modelData; width: 312; height: Math.max(20, val.implicitHeight)
                    Label_ { text: modelData[0]; color: T.dim; height: 20 }
                    Label_ { id: val; anchors.right: parent.right; width: 200; horizontalAlignment: Text.AlignRight; wrapMode: Text.Wrap; elide: Text.ElideNone; text: modelData[1] || "--" } } }
            Btn { visible: i.action !== ""; text: i.action; width: parent.width; onClicked: i.act() } } }
}
