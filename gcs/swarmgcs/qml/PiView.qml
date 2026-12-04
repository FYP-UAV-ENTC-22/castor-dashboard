import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import "."
// One Pi's own view: its card, and per component the version it runs, others to switch to, and the
// images stored on the Pi. Everything here goes through the update gate (fleet.py: switch).
Item {
    id: p
    property var h: ({})
    signal edit
    signal gone
    readonly property var parts: p.h.parts || []
    readonly property bool busy: (p.h.note || "").slice(-3) === "..."
    readonly property bool old: p.parts.some(x => x.switchable && !x.version)
    implicitHeight: Math.max(card.implicitHeight, right.implicitHeight)
    readonly property string name: p.h.name || ""
    onNameChanged: card.again = false
    FleetCard { id: card; width: 300; height: p.implicitHeight; h: p.h; open: true }
    Rectangle { id: right; anchors { left: card.right; leftMargin: 8; right: parent.right } height: p.implicitHeight; implicitHeight: col.implicitHeight + 24
        color: T.panel; border.color: T.line; radius: 4
        ColumnLayout { id: col; anchors { left: parent.left; right: parent.right; top: parent.top; margins: 12 } spacing: 0
            RowLayout { Layout.fillWidth: true; Layout.preferredHeight: 24; spacing: 10
                Repeater { model: [["Component", 110], ["Runs", 70], ["Switch to", 264], ["Also stored on the Pi", 0]]
                    Label_ { required property var modelData; text: modelData[0]; color: T.dim; font.pixelSize: T.small
                        Layout.preferredWidth: modelData[1]; Layout.fillWidth: modelData[1] === 0 } } }
            Repeater { model: p.parts.length
                ColumnLayout { id: r; required property int index; readonly property var m: p.parts[index] || ({ choices: [], stored: [] }); Layout.fillWidth: true; spacing: 0
                    // the list as text: it must not reset the open menu at every snapshot
                    readonly property string choices: JSON.stringify(r.m.choices)
                    Rectangle { Layout.fillWidth: true; height: 1; color: T.line }
                    RowLayout { Layout.fillWidth: true; Layout.topMargin: 5; Layout.bottomMargin: 5; spacing: 10
                        Row { Layout.preferredWidth: 110; spacing: 6
                            Rectangle { width: 8; height: 8; radius: 4; anchors.verticalCenter: parent.verticalCenter; color: T.container(r.m.state) }
                            Label_ { text: r.m.name || "" } }
                        Label_ { Layout.preferredWidth: 70; text: r.m.version || "no version"; color: r.m.version ? T.text : T.dim; font.weight: r.m.version ? Font.DemiBold : Font.Normal }
                        Row { Layout.preferredWidth: 264; spacing: 6
                            Combo { id: pick; visible: !!r.m.switchable && count > 0; width: 180; model: JSON.parse(r.choices)
                                onModelChanged: currentIndex = Math.max(0, model.findIndex(x => x.ok)); Component.onCompleted: modelChanged() }
                            ConfirmBtn { visible: pick.visible; label: "Switch"; ask: "Restart it?"
                                enabled: !p.busy && p.h.gateState === "good" && !!pick.model[pick.currentIndex] && pick.model[pick.currentIndex].ok
                                onConfirmed: gcs.fleetSwitch(p.h.name, r.m.name, pick.currentValue) }
                            Label_ { visible: !pick.visible; height: T.control; color: T.faint; font.pixelSize: T.small; text: r.m.switchable ? "no other version" : "comes with the release" } }
                        Flow { Layout.fillWidth: true; spacing: 6
                            Repeater { model: (r.m.stored || []).length
                                Row { id: s; required property int index; readonly property var i: r.m.stored[index] || ({}); spacing: 4
                                    Label_ { height: T.control; font.pixelSize: T.small; text: (s.i.version || "") + "  " + (s.i.size || "") }
                                    ConfirmBtn { label: "Delete"; ask: "Delete it?"; enabled: !p.busy; onConfirmed: gcs.fleetDeleteImage(p.h.name, s.i.id) } } }
                            Label_ { visible: (r.m.stored || []).length === 0; height: T.control; color: T.faint; font.pixelSize: T.small; text: r.m.switchable ? "nothing" : "" } } } } }
            Label_ { visible: p.parts.length === 0; Layout.fillWidth: true; Layout.preferredHeight: 40; color: T.faint
                text: p.h.ms === undefined ? "Connect to this Pi to see its components" : p.h.ready ? "Nothing deployed yet: choose a release and Deploy" : "Set this Pi up first" }
            Rectangle { Layout.fillWidth: true; height: 1; color: T.line }
            Label_ { Layout.fillWidth: true; Layout.topMargin: 8; wrapMode: Text.WordWrap; font.pixelSize: T.small; color: p.old ? T.state("warn") : T.dim
                text: p.old ? "These images are from before versions: deploy a release once, then single components can be switched."
                    : "Switch downloads that version if the Pi does not have it and restarts this one container. The version it ran before stays on the Pi. A version marked “other messages” was built with different ROS messages than the rest and would not understand them." }
            RowLayout { Layout.fillWidth: true; Layout.topMargin: 10; spacing: 8
                Btn { text: "Terminal"; onClicked: gcs.termOpen(p.h.name) }
                Btn { text: "Desktop"; onClicked: gcs.deskOpen(p.h.name) }
                ConfirmBtn { label: "Restart"; ask: "Restart the Pi?"; enabled: p.h.ms !== undefined && !p.busy; onConfirmed: gcs.fleetPower(p.h.name, "reboot", "") }
                ConfirmBtn { label: "Shut down"; ask: "Shut the Pi down?"; enabled: p.h.ms !== undefined && !p.busy; onConfirmed: gcs.fleetPower(p.h.name, "poweroff", "") }
                Btn { visible: !!p.h.ready; text: "Set up again"; enabled: p.h.ms !== undefined && !p.busy; onClicked: card.again = !card.again }
                Btn { text: "Edit"; onClicked: p.edit() }
                ConfirmBtn { label: "Remove from the list"; ask: "Remove " + (p.h.title || "") + "?"; onConfirmed: { gcs.fleetRemove(p.h.name); p.gone() } }
                Label_ { Layout.fillWidth: true; color: T.faint; font.pixelSize: T.small; text: "Removing it here changes nothing on the Pi" } } } }
}
