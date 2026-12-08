import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import "."
Item {
    id: p
    property string src: ""
    property string level: ""
    property var targets: []          // hosts chosen for the next deploy
    property string view: "cards"     // cards | pi (one Pi's own view) | form (add or edit one)
    function apply() { gcs.fleetFilter(p.src, p.level, find.text) }
    function toggle(n) { p.targets = p.targets.indexOf(n) >= 0 ? p.targets.filter(x => x !== n) : p.targets.concat([n]) }
    function open(n) { p.src = ""; gcs.fleetSelect(n); p.apply(); p.view = "pi" }
    readonly property var rel: gcs.fleetReleases.find(r => r.id === rels.currentValue) || ({})
    readonly property string relList: JSON.stringify(gcs.fleetReleases.map(r => ({ text: r.text, value: r.id })))
    readonly property bool working: (gcs.fleetDeployNote[0] || "").slice(-3) === "..."       // one download or deploy at a time
    readonly property int online: gcs.fleet.filter(x => x.ms !== undefined).length
    ColumnLayout { anchors { fill: parent; margins: 8 } spacing: 8
        RowLayout { Layout.fillWidth: true; Layout.maximumHeight: T.control; spacing: 8
            Btn { visible: p.view !== "cards"; text: "←  All Pis"; tip: "Back to the cards of every Pi"; onClicked: p.view = "cards" }
            Label_ { text: p.view === "cards" ? p.online + " of " + gcs.fleet.length + " Pis connected" : p.view === "pi" ? gcs.fleetHost.title || "" : ""; font.weight: Font.DemiBold; font.pixelSize: T.head }
            Item { Layout.fillWidth: true }
            Btn { text: "Refresh"; tip: "Ask every Pi again for its state, its containers and its logs"; onClicked: { gcs.fleetConnect(""); gcs.fleetRefresh() } }
            Btn { visible: p.view === "cards"; text: "Add Pi"; tip: "Put another Pi in the list: its name, address and login"; onClicked: { form.load(null); p.view = "form" } } }
        // the cards, or one Pi alone in their place; scrolls when it does not fit
        Flickable { id: fl; Layout.fillWidth: true; Layout.fillHeight: true; Layout.preferredHeight: 3; Layout.minimumHeight: Math.min(180, contentHeight); Layout.maximumHeight: Math.max(60, contentHeight); clip: true
            contentWidth: width; contentHeight: p.view === "cards" ? grid.implicitHeight : p.view === "pi" ? pi.implicitHeight : form.implicitHeight
            acceptedButtons: Qt.NoButton; boundsBehavior: Flickable.StopAtBounds      // wheel and bar: a drag selects text
            onContentHeightChanged: returnToBounds()
            ScrollBar.vertical: ScrollBar { policy: fl.contentHeight > fl.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
            readonly property int inner: width - (contentHeight > height ? 12 : 0)
            GridLayout { id: grid; visible: p.view === "cards"; width: fl.inner; columns: Math.max(1, Math.floor((fl.inner + 8) / 238)); rowSpacing: 8; columnSpacing: 8; uniformCellWidths: true
                // keyed by count, not by the list: a new snapshot every few seconds must not rebuild
                // the cards (a password being typed would be lost)
                Repeater { model: gcs.fleet.length
                    FleetCard { required property int index; h: gcs.fleet[index] || ({})
                        Layout.fillWidth: true; Layout.fillHeight: true; onPicked: p.open(h.name) } }
                Label_ { visible: gcs.fleet.length === 0; Layout.fillWidth: true; Layout.preferredHeight: 60; horizontalAlignment: Text.AlignHCenter; text: "No Pis in the list: Add Pi"; color: T.dim } }
            PiView { id: pi; visible: p.view === "pi"; width: fl.inner; h: gcs.fleetHost; onEdit: { form.load(gcs.fleetHost); p.view = "form" } onGone: p.view = "cards" }
            PiForm { id: form; visible: p.view === "form"; width: fl.inner; onDone: name => { if (name && form.old) p.open(name); else p.view = "cards" } } }
        // deploy: a release (castor-main build, every image by digest), first to this laptop, from here to the chosen Pis
        Rectangle { visible: p.view === "cards"; Layout.fillWidth: true; Layout.preferredHeight: 74; color: T.panel; border.color: T.line; radius: 4
            Row { x: 12; y: 6; spacing: 8
                Label_ { text: "Release"; font.weight: Font.DemiBold; height: T.control; width: 66 }
                // the list as text: what is said about a release must not close the open menu or reset the choice
                Combo { id: rels; width: 540; model: JSON.parse(p.relList || "[]")
                    tip: "One build of castor-main: the image of every component, each pinned by digest"
                    property string kept: ""; onActivated: kept = currentValue; onModelChanged: currentIndex = Math.max(0, model.findIndex(x => x.value === kept)) }
                Btn { visible: !p.rel.here; text: "Download to this laptop"; enabled: !!p.rel.id && !p.working
                    tip: "Fetch the images of this release to this laptop. The Pis then copy them from here, not from the internet"
                    onClicked: gcs.fleetDownload(p.rel.id) }
                Label_ { visible: !!p.rel.here; height: T.control; text: "On this laptop, " + (p.rel.size || ""); color: T.state("good"); font.pixelSize: T.small
                    Tip { text: "The images of this release are on this laptop and ready to go to the Pis" } }
                ConfirmBtn { visible: !!p.rel.here; label: "Delete"; ask: "Delete the copy?"; enabled: !p.working
                    tip: "Delete this laptop's copy of the release. What the Pis already have stays"; onConfirmed: gcs.fleetForget(p.rel.id) } }
            Row { id: dep; x: 12; y: 40; spacing: 8
                Label_ { text: "To"; font.weight: Font.DemiBold; height: T.control; width: 66 }
                Repeater { model: gcs.fleet.length
                    Chip { required property int index; readonly property var hh: gcs.fleet[index] || ({}); y: 2
                        text: hh.title || ""; on: p.targets.indexOf(hh.name) >= 0
                        tip: "Deploy to this Pi as well, or leave it out"; onClicked: p.toggle(hh.name) } }
                Btn { primary: true; text: "Deploy"; enabled: !!p.rel.id && p.targets.length > 0 && !p.working
                    tip: "Copy the release to the Pis chosen here and start it there"
                    onClicked: gcs.fleetDeploy(p.targets, p.rel.id) } }
            Label_ { anchors { left: dep.right; leftMargin: 16; right: parent.right; rightMargin: 12 } y: 40; height: T.control
                text: gcs.fleetDeployNote[0] || "Pis copy the images from this laptop; they restart only if every Pi has them"; font.pixelSize: T.small
                color: gcs.fleetDeployNote[1] ? T.state(gcs.fleetDeployNote[1]) : T.faint } }
        // team keys: who besides this laptop may log in to the Pis (a marked block of authorized_keys)
        Rectangle { visible: p.view === "cards"; Layout.fillWidth: true; Layout.preferredHeight: 40; color: T.panel; border.color: T.line; radius: 4
            Row { id: tk; x: 12; anchors.verticalCenter: parent.verticalCenter; spacing: 8
                Label_ { text: "Team keys"; font.weight: Font.DemiBold; height: T.control }
                Repeater { model: gcs.fleetTeam
                    Rectangle { required property var modelData; y: 2; height: 24; radius: 3; color: T.field; width: kt.implicitWidth + 40
                        Label_ { id: kt; x: 10; height: 24; text: modelData.title; font.pixelSize: T.small }
                        Label_ { id: kx; anchors.right: parent.right; anchors.rightMargin: 9; height: 24; text: "\u00d7"; color: kma.containsMouse ? T.text : T.dim }
                        MouseArea { id: kma; anchors { fill: kx; margins: -5 } hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                            ToolTip.visible: containsMouse; ToolTip.delay: T.tipWait; ToolTip.text: "Take this key off the list. Write to Pis then removes it from the Pis"
                            onClicked: gcs.fleetTeamRemove(modelData.key) } } }
                Label_ { visible: gcs.fleetTeam.length === 0; text: "none yet"; color: T.faint; height: T.control; font.pixelSize: T.small }
                Field { id: newkey; width: 300; placeholderText: "Paste a public key (one .pub line)"
                    tip: "One line from somebody's id_ed25519.pub or id_rsa.pub, so that laptop may log in to the Pis"
                    onAccepted: if (addk.enabled) addk.clicked() }
                Btn { id: addk; text: "Add"; enabled: newkey.text.trim() !== ""; tip: "Put the key in the list here. Nothing reaches the Pis until Write to Pis"
                    onClicked: { gcs.fleetTeamAdd(newkey.text); newkey.text = "" } }
                Btn { text: "Write to Pis"; tip: "Write this list into every Pi that answers, as a block of its own in authorized_keys"; onClicked: gcs.fleetTeamWrite() } }
            Label_ { anchors { left: tk.right; leftMargin: 16; right: parent.right; rightMargin: 12; verticalCenter: parent.verticalCenter } height: T.control
                text: gcs.fleetTeamNote[0] || "Keys of the people and laptops allowed onto every Pi"; font.pixelSize: T.small
                color: gcs.fleetTeamNote[1] ? T.state(gcs.fleetTeamNote[1]) : T.faint } }
        Rectangle { Layout.fillWidth: true; Layout.fillHeight: true; Layout.preferredHeight: 2; Layout.minimumHeight: 140; color: T.panel; border.color: T.line; radius: 4; clip: true
            Row { id: bar; x: 12; y: 6; height: 30; spacing: 2
                Label_ { text: "Log  " + (gcs.fleetHost.title || ""); font.weight: Font.DemiBold; height: 30; width: 104 }
                Repeater { model: [""].concat((gcs.fleetHost.containers || []).map(x => x.short))
                    Chip { required property string modelData; text: modelData || "All"; on: p.src === modelData
                        tip: modelData ? "Only the lines of the " + modelData + " container" : "Lines of every container on this Pi"
                        onClicked: { p.src = modelData; p.apply() } } }
                Item { width: 16; height: 1 }
                Repeater { model: [["All levels", "", "Every line"], ["Warnings", "warn", "Only warnings and errors"], ["Errors", "error", "Only errors"]]
                    Chip { required property var modelData; text: modelData[0]; on: p.level === modelData[1]; tip: modelData[2]; onClicked: { p.level = modelData[1]; p.apply() } } } }
            Row { anchors { right: parent.right; rightMargin: 8; top: bar.top; topMargin: 1 } spacing: 10
                Label_ { height: 28; color: T.dim; font.pixelSize: T.small
                    text: find.text || p.src || p.level ? gcs.fleetCount + " of " + gcs.fleetTotal : gcs.fleetTotal + " lines" }
                Field { id: find; width: 200; placeholderText: "Search the log"; tip: "Show only the lines that have this text in them"; onTextChanged: p.apply() }
                Btn { text: "Copy"; enabled: gcs.fleetCount > 0; tip: "Copy the lines shown here as text"; onClicked: gcs.copy(gcs.fleetLogText()) } }
            ListView { id: list; property bool follow: true
                anchors { top: bar.bottom; topMargin: 4; left: parent.left; right: parent.right; bottom: foot.top; bottomMargin: 2 } clip: true; model: gcs.fleetLog
                onCountChanged: if (follow) Qt.callLater(positionViewAtEnd)
                onHeightChanged: if (follow) Qt.callLater(positionViewAtEnd)
                onContentYChanged: if (moving || bar_.pressed) follow = atYEnd
                ScrollBar.vertical: ScrollBar { id: bar_; policy: ScrollBar.AsNeeded }
                boundsBehavior: Flickable.StopAtBounds; acceptedButtons: Qt.NoButton      // wheel and bar: a drag selects text
                delegate: Item { id: dl; required property string clock; required property string src; required property string level
                    required property string state; required property string text; width: list.width; height: 19
                    Rectangle { width: 3; height: 15; y: 2; x: 4; color: dl.state === "norm" ? "transparent" : T.state(dl.state) }
                    Label_ { x: 14; height: 19; text: dl.clock; color: T.dim; font.pixelSize: T.small }
                    Label_ { x: 80; height: 19; width: 96; text: dl.src; color: T.dim; font.pixelSize: T.small }
                    Label_ { x: 182; height: 19; width: list.width - 196; text: dl.text; font.pixelSize: T.small
                        color: dl.state === "norm" ? T.text : T.state(dl.state) } } }
            Label_ { anchors.centerIn: parent; visible: gcs.fleetTotal === 0; color: T.faint
                text: gcs.fleetHost.containers && gcs.fleetHost.containers.length ? "No log lines yet" : "This Pi runs no CASTOR containers" }
            Label_ { id: foot; anchors { left: parent.left; right: parent.right; bottom: parent.bottom; leftMargin: 12; bottomMargin: 4 } height: 20
                text: gcs.fleetSel ? "Kept in " + gcs.fleetDir + "/logs/" + gcs.fleetSel + "/" : ""; color: T.faint; font.pixelSize: T.small }
            Label_ { anchors { right: parent.right; bottom: parent.bottom; rightMargin: 12; bottomMargin: 4 } height: 20
                visible: gcs.fleetKey !== ""; text: "This laptop's key: " + gcs.fleetKey; color: T.faint; font.pixelSize: T.small } }
    }
}
