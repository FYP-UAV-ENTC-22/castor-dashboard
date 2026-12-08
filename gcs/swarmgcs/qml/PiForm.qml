import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import "."
// Add a Pi to fleet/fleet.json, or change one.
Rectangle {
    id: f
    property string old: ""
    signal done(string name)
    implicitHeight: col.implicitHeight + 28
    color: T.panel; border.color: T.line; radius: 4
    function load(h) {
        f.old = h ? h.name : ""; err.text = ""
        const m = h ? null : Math.max(0, ...gcs.fleet.map(x => x.slot || 0)) + 1
        name.text = h ? h.name : ""; slot.text = String(h ? h.slot : m); host.text = h && h.host !== h.name + ".local" ? h.host : ""
        user.text = h && h.user !== h.name ? h.user : ""; title.text = h ? h.title : ""
        role.currentIndex = Math.max(0, role.model.findIndex(x => x.value === (h ? h.role : "drone"))); name.forceActiveFocus() }
    function save() {
        err.text = gcs.fleetSave({ name: name.text, role: role.currentValue, slot: slot.text, host: host.text, user: user.text, title: title.text }, f.old)
        if (!err.text) f.done(name.text.trim()) }
    GridLayout { id: col; anchors { left: parent.left; top: parent.top; margins: 14 } columns: 3; rowSpacing: 8; columnSpacing: 14
        Label_ { Layout.columnSpan: 3; text: f.old ? "Edit " + f.old : "Add a Pi"; font.pixelSize: T.head; font.weight: Font.DemiBold }
        Label_ { text: "Name"; color: T.dim }
        Field { id: name; placeholderText: "drone4"; onAccepted: f.save() }
        Label_ { text: "The Pi's host name. The other fields follow from it when left empty."; color: T.faint; font.pixelSize: T.small }
        Label_ { text: "Role"; color: T.dim }
        Combo { id: role; model: [{ text: "Drone", value: "drone" }, { text: "Test Pi", value: "test" }] }
        Label_ { text: "Both run all components. A test Pi belongs to no drone on the Fly page."; color: T.faint; font.pixelSize: T.small }
        Label_ { text: "Number"; color: T.dim }
        Field { id: slot; onAccepted: f.save() }
        Label_ { text: "The flight controller's MAV_SYS_ID. 1 to 4 have the colours of the Fly page."; color: T.faint; font.pixelSize: T.small }
        Label_ { text: "Address"; color: T.dim }
        Field { id: host; placeholderText: (name.text || "drone4") + ".local"; onAccepted: f.save() }
        Label_ { text: "A host name or an IPv4 address"; color: T.faint; font.pixelSize: T.small }
        Label_ { text: "User"; color: T.dim }
        Field { id: user; placeholderText: name.text || "drone4"; onAccepted: f.save() }
        Label_ { text: "The login on the Pi"; color: T.faint; font.pixelSize: T.small }
        Label_ { text: "Title"; color: T.dim }
        Field { id: title; onAccepted: f.save() }
        Label_ { text: "What the card says; empty: from the name"; color: T.faint; font.pixelSize: T.small }
        Item { Layout.columnSpan: 3; Layout.preferredHeight: T.control; Layout.fillWidth: true
            Row { spacing: 8
                Btn { primary: true; text: f.old ? "Save" : "Add"; enabled: name.text.trim() !== ""
                    tip: "Write it into the fleet's fleet.json. Nothing on the Pi itself changes"; onClicked: f.save() }
                Btn { text: "Cancel"; tip: "Leave the list as it was"; onClicked: f.done(f.old) }
                Label_ { id: err; height: T.control; color: T.state("bad") } } }
        Label_ { Layout.columnSpan: 3; color: T.faint; font.pixelSize: T.small; text: "Saved in " + gcs.fleetConf + "/fleet.json. Commit that file to share it with the team." } }
}
