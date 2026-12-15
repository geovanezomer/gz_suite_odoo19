/** Copyright (C) NexGen Solutions */
/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { ActionMenus } from "@web/search/action_menus/action_menus";
import { getModelRestrictions } from "./access_management";

patch(ActionMenus.prototype, {
    async getActionItems(props) {
        const restrictions = getModelRestrictions(props.resModel);
        if (restrictions.hide_action) {
            return [];
        }
        return super.getActionItems(props);
    }
});
