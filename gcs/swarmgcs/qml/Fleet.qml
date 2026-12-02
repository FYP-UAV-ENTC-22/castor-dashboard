import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import "."
Item {
    id: p
    property string src: ""
    property string level: ""
    property var targets: []          // hosts chosen for the next deploy
    function apply() { gcs.fleetFilter(p.src, p.level, find.text) }
    function toggle(n) { p.targets = p.targets.indexOf(n) >= 0 ? p.targets.filter(x => x !== n) : p.targets.concat([n]) }
    ColumnLayout { anchors { fill: parent; margins: 8 } spacing: 8
        RowLayout { Layout.fillWidth: true; Layout.preferredHeight: 446; Layout.maximumHeight: 446; spacing: 8
            // keyed by count, not by the list: a new snapshot every few seconds must not rebuild
            // the cards (a password being typed would be lost)
            Repeater { model: gcs.fleet.length
                FleetCard { required property int index; h: gcs.fleet[index] || ({}); selected: gcs.fleetSel === h.name
                    Layout.fillWidth: true; Layout.fillHeight: true; Layout.preferredWidth: 1
                    onPicked: { p.src = ""; gcs.fleetSelect(h.name); p.apply() } } }
            Label_ { visible: gcs.fleet.length === 0; Layout.fillWidth: true; horizontalAlignment: Text.AlignHCenter; text: "Looking for the fleet..."; color: T.dim } }
        // deploy: a release (castor-main build, every image by digest) to the chosen Pis
        Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 44; color: T.panel; border.color: T.line; radius: 4
            Row { id: dep; x: 12; anchors.verticalCenter: parent.verticalCenter; spacing: 8
                Label_ { text: "Release"; font.weight: Font.DemiBold; height: 32 }
                Combo { id: rel; width: 360
                    model: gcs.fleetReleases.map(r => ({ text: r.id + "  " + r.title + (r.made ? "" : "   (not made yet)"), value: r.id })) }
                Btn { text: "Refresh"; onClicked: gcs.fleetRefresh() }
                Item { width: 8; height: 1 }
                Label_ { text: "to"; height: 32; color: T.dim }
                Repeater { model: gcs.fleet.length
                    Chip { required property int index; readonly property var hh: gcs.fleet[index] || ({}); y: 3
                        text: hh.title || ""; on: p.targets.indexOf(hh.name) >= 0; onClicked: p.toggle(hh.name) } }
                Btn { primary: true; text: "Deploy"; enabled: rel.currentIndex >= 0 && p.targets.length > 0
                    onClicked: gcs.fleetDeploy(p.targets, rel.currentValue) } }
            Label_ { anchors { left: dep.right; leftMargin: 16; right: parent.right; rightMargin: 12; verticalCenter: parent.verticalCenter } height: 32
                text: gcs.fleetDeployNote[0] || "Pis pull first; they restart only if every pull worked"; font.pixelSize: 13
                color: gcs.fleetDeployNote[1] ? T.state(gcs.fleetDeployNote[1]) : T.faint } }
        // team keys: who besides this laptop may log in to the Pis (a marked block of authorized_keys)
        Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 44; color: T.panel; border.color: T.line; radius: 4
            Row { id: tk; x: 12; anchors.verticalCenter: parent.verticalCenter; spacing: 8
                Label_ { text: "Team keys"; font.weight: Font.DemiBold; height: 32 }
                Repeater { model: gcs.fleetTeam
                    Rectangle { required property var modelData; y: 3; height: 26; radius: 3; color: T.field; width: kt.implicitWidth + 40
                        Label_ { id: kt; x: 10; height: 26; text: modelData.title; font.pixelSize: 13 }
                        Label_ { id: kx; anchors.right: parent.right; anchors.rightMargin: 9; height: 26; text: "\u00d7"; color: kma.containsMouse ? T.text : T.dim }
                        MouseArea { id: kma; anchors { fill: kx; margins: -5 } hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                            onClicked: gcs.fleetTeamRemove(modelData.key) } } }
                Label_ { visible: gcs.fleetTeam.length === 0; text: "none yet"; color: T.faint; height: 32; font.pixelSize: 13 }
                Field { id: newkey; width: 300; implicitHeight: 32; placeholderText: "Paste a public key (one .pub line)"; onAccepted: if (addk.enabled) addk.clicked() }
                Btn { id: addk; text: "Add"; enabled: newkey.text.trim() !== ""; onClicked: { gcs.fleetTeamAdd(newkey.text); newkey.text = "" } }
                Btn { text: "Write to Pis"; onClicked: gcs.fleetTeamWrite() } }
            Label_ { anchors { left: tk.right; leftMargin: 16; right: parent.right; rightMargin: 12; verticalCenter: parent.verticalCenter } height: 32
                text: gcs.fleetTeamNote[0] || "Keys of the people and laptops allowed onto every Pi"; font.pixelSize: 13
                color: gcs.fleetTeamNote[1] ? T.state(gcs.fleetTeamNote[1]) : T.faint } }
        Rectangle { Layout.fillWidth: true; Layout.fillHeight: true; color: T.panel; border.color: T.line; radius: 4; clip: true
            Row { id: bar; x: 12; y: 6; height: 30; spacing: 2
                Label_ { text: "Log  " + (gcs.fleetHost.title || ""); font.weight: Font.DemiBold; height: 30; width: 104 }
                Repeater { model: [""].concat((gcs.fleetHost.containers || []).map(x => x.short))
                    Chip { required property string modelData; text: modelData || "All"; on: p.src === modelData; onClicked: { p.src = modelData; p.apply() } } }
                Item { width: 16; height: 1 }
                Repeater { model: [["All levels", ""], ["Warnings", "warn"], ["Errors", "error"]]
                    Chip { required property var modelData; text: modelData[0]; on: p.level === modelData[1]; onClicked: { p.level = modelData[1]; p.apply() } } } }
            Row { anchors { right: parent.right; rightMargin: 8; top: bar.top; topMargin: 1 } spacing: 10
                Label_ { height: 28; color: T.dim; font.pixelSize: 13
                    text: find.text || p.src || p.level ? gcs.fleetCount + " of " + gcs.fleetTotal : gcs.fleetTotal + " lines" }
                Field { id: find; width: 200; implicitHeight: 28; placeholderText: "Search the log"; onTextChanged: p.apply() } }
            ListView { id: list; property bool follow: true
                anchors { top: bar.bottom; topMargin: 4; left: parent.left; right: parent.right; bottom: foot.top; bottomMargin: 2 } clip: true; model: gcs.fleetLog
                onCountChanged: if (follow) Qt.callLater(positionViewAtEnd)
                onHeightChanged: if (follow) Qt.callLater(positionViewAtEnd)
                onMovementEnded: follow = atYEnd
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; onPressedChanged: if (!pressed) list.follow = list.atYEnd }
                boundsBehavior: Flickable.StopAtBounds
                delegate: Item { id: dl; required property string clock; required property string src; required property string level
                    required property string state; required property string text; width: list.width; height: 22
                    Rectangle { width: 3; height: 18; y: 2; x: 4; color: dl.state === "norm" ? "transparent" : T.state(dl.state) }
                    Label_ { x: 14; height: 22; text: dl.clock; color: T.dim; font.pixelSize: 13 }
                    Label_ { x: 80; height: 22; width: 96; text: dl.src; color: T.dim; font.pixelSize: 13 }
                    Label_ { x: 182; height: 22; width: list.width - 196; text: dl.text; font.pixelSize: 13; textFormat: Text.PlainText
                        color: dl.state === "norm" ? T.text : T.state(dl.state) } } }
            Label_ { anchors.centerIn: parent; visible: gcs.fleetTotal === 0; color: T.faint
                text: gcs.fleetHost.containers && gcs.fleetHost.containers.length ? "No log lines yet" : "This Pi runs no CASTOR containers" }
            Label_ { id: foot; anchors { left: parent.left; right: parent.right; bottom: parent.bottom; leftMargin: 12; bottomMargin: 4 } height: 20
                text: gcs.fleetSel ? "Kept in " + gcs.fleetDir + "/logs/" + gcs.fleetSel + "/" : ""; color: T.faint; font.pixelSize: 12 }
            Label_ { anchors { right: parent.right; bottom: parent.bottom; rightMargin: 12; bottomMargin: 4 } height: 20
                visible: gcs.fleetKey !== ""; text: "This laptop's key: " + gcs.fleetKey; color: T.faint; font.pixelSize: 12 } }
    }
}
