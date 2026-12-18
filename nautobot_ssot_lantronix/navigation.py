"""Navigation menu entries."""

from nautobot.apps.ui import NavMenuAddButton, NavMenuGroup, NavMenuItem, NavMenuTab

menu_items = (
    NavMenuTab(
        name="Apps",
        groups=(
            NavMenuGroup(
                name="Lantronix SSoT",
                weight=1000,
                items=(
                    NavMenuItem(
                        link="plugins:nautobot_ssot_lantronix:slccertificatepin_list",
                        name="SLC certificate pins",
                        permissions=["nautobot_ssot_lantronix.view_slccertificatepin"],
                        buttons=(
                            NavMenuAddButton(
                                link="plugins:nautobot_ssot_lantronix:slccertificatepin_add",
                                permissions=["nautobot_ssot_lantronix.add_slccertificatepin"],
                            ),
                        ),
                    ),
                ),
            ),
        ),
    ),
)
