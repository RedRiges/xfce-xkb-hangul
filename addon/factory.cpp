// SPDX-License-Identifier: GPL-3.0-only
#include "input-policy.h"
#include <fcitx/addonfactory.h>
#include <fcitx/addonmanager.h>

class PolicyFactory : public fcitx::AddonFactory {
    fcitx::AddonInstance *create(fcitx::AddonManager *manager) override {
        return new xfce_hangul::InputPolicy(manager->instance());
    }
};
FCITX_ADDON_FACTORY(PolicyFactory)
