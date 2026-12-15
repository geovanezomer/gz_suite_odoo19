/** Copyright (C) NexGen Solutions */
/** @odoo-module **/

import { Component, useState, useRef } from "@odoo/owl";
import { Dropdown } from "@web/core/dropdown/dropdown";
import { DropdownItem } from "@web/core/dropdown/dropdown_item";
import { useDropdownState } from "@web/core/dropdown/dropdown_hooks";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { user } from "@web/core/user";
import { _t } from "@web/core/l10n/translation";
import { getAccessManagement } from "./access_management";

export class SwitchUserMenu extends Component {
    static template = "access_management_ai.SwitchUserMenu";
    static components = { Dropdown, DropdownItem };
    static props = {};

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.dropdown = useDropdownState();
        this.searchRef = useRef("search");
        this.state = useState({
            search: "",
            loading: false,
            users: [],
        });
        this._searchTimer = null;
    }

    get am() {
        return getAccessManagement();
    }

    get canSearchUsers() {
        return Boolean(this.am.is_access_admin);
    }

    get switchFrom() {
        return this.am.switch_from || null;
    }

    get buttonTitle() {
        if (this.switchFrom) {
            const name = this.switchFrom.name || this.switchFrom.login || "";
            return name
                ? `${_t("Switch User")} — ${_t("switched from")} ${name}`
                : _t("Switch User — currently impersonating another user");
        }
        return _t("Switch User");
    }

    get currentUserName() {
        return user.name;
    }

    async onBeforeOpen() {
        if (this.canSearchUsers) {
            await this.loadUsers();
        }
    }

    onSearchInput(ev) {
        this.state.search = ev.target.value || "";
        clearTimeout(this._searchTimer);
        this._searchTimer = setTimeout(() => this.loadUsers(), 250);
    }

    async loadUsers() {
        if (!this.canSearchUsers) {
            return;
        }
        this.state.loading = true;
        try {
            this.state.users = await this.orm.call(
                "res.users",
                "am_search_switchable_users",
                [this.state.search, 25]
            );
        } catch (error) {
            this.state.users = [];
            this.notification.add(_t("Unable to load users."), { type: "danger" });
            throw error;
        } finally {
            this.state.loading = false;
        }
    }

    switchToUser(userId, userName) {
        const label = userName || _t("this user");
        if (!confirm(`${_t("Switch your session to")} ${label}?`)) {
            return;
        }
        window.location.href = `/access_management/login_as/${userId}`;
    }

    switchBack() {
        const name = this.switchFrom?.name || _t("your account");
        if (!confirm(`${_t("Switch back to")} ${name}?`)) {
            return;
        }
        window.location.href = "/access_management/switch_back";
    }
}

export const systrayItem = {
    Component: SwitchUserMenu,
    isDisplayed: () => Boolean(getAccessManagement().can_switch_user),
};

registry.category("systray").add("access_management_ai.SwitchUserMenu", systrayItem, {
    sequence: 15,
});
