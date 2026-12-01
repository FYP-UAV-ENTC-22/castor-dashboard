import QtQuick
import QtQuick.Layouts
import "."
Item {
    ColumnLayout { anchors { fill: parent; margins: 8 } spacing: 8
        RowLayout { Layout.fillWidth: true; Layout.preferredHeight: 386; Layout.maximumHeight: 386; spacing: 8
            Repeater { model: gcs.drones; Vehicle { required property var modelData; drone: modelData; Layout.fillWidth: true; Layout.fillHeight: true; Layout.preferredWidth: 1 } } }
        RowLayout { Layout.fillWidth: true; Layout.fillHeight: true; spacing: 8
            Messages { Layout.fillWidth: true; Layout.fillHeight: true; Layout.preferredWidth: 3 }
            Plan { Layout.fillWidth: true; Layout.fillHeight: true; Layout.preferredWidth: 2 } } }
}
