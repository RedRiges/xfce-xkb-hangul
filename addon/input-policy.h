// SPDX-License-Identifier: GPL-3.0-only
#pragma once
#include <string>
#include <unordered_map>
#include <vector>
#include <fcitx-config/configuration.h>
#include <fcitx-config/option.h>
#include <fcitx/addoninstance.h>
#include <fcitx/instance.h>

namespace xfce_hangul {
FCITX_CONFIGURATION(PolicyConfig,
    fcitx::Option<std::vector<std::string>> fixedPrograms{
        this, "FixedEnglishPrograms", "Applications with fixed English input",
        {"emacs", "emacs-gtk", "emacs-pgtk", "emacs-x"}};);

// No window tracking or private Fcitx API: frontends supply the program identity.
class InputPolicy : public fcitx::AddonInstance {
public:
    explicit InputPolicy(fcitx::Instance *instance);
    void reloadConfig() override;
    const fcitx::Configuration *getConfig() const override { return &config_; }
    void setConfig(const fcitx::RawConfig &config) override;

private:
    struct SharedState {
        std::string method = "keyboard-us";
        std::string alternate;
    };
    bool supported() const;
    bool fixed(const fcitx::InputContext *ic) const;
    bool restricted(const fcitx::InputContext *ic) const;
    SharedState &state();
    void apply(fcitx::InputContext *ic);
    void reconcile();
    void switched(fcitx::InputContextSwitchInputMethodEvent &event);
    fcitx::Instance *instance_;
    PolicyConfig config_;
    bool applying_ = false;
    std::unordered_map<std::string, SharedState> states_;
    std::vector<std::unique_ptr<fcitx::HandlerTableEntry<fcitx::EventHandler>>> handlers_;
};
} // namespace xfce_hangul
