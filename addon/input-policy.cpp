// SPDX-License-Identifier: GPL-3.0-only
#include "input-policy.h"
#include <algorithm>
#include <cctype>
#include <fcitx-config/iniparser.h>
#include <fcitx-utils/capabilityflags.h>
#include <fcitx/globalconfig.h>
#include <fcitx/inputcontext.h>
#include <fcitx/inputcontextmanager.h>
#include <fcitx/inputmethodgroup.h>
#include <fcitx/inputmethodmanager.h>

using namespace fcitx;
namespace xfce_hangul {
namespace {
constexpr auto english = "keyboard-us";
constexpr auto configFile = "conf/xfce-input-policy.conf";

std::string programName(std::string name) {
    name.erase(0, name.find_last_of('/') == std::string::npos ? 0 : name.find_last_of('/') + 1);
    std::transform(name.begin(), name.end(), name.begin(),
                   [](unsigned char c) { return std::tolower(c); });
    // Distribution binaries can be named emacs-30.2. Do not match emacsclient
    // or arbitrary prefixes such as emacs-notes.
    auto dash = name.find_last_of('-');
    if (dash != std::string::npos && dash + 1 < name.size() &&
        std::isdigit(static_cast<unsigned char>(name[dash + 1])) &&
        name.find_first_not_of("0123456789.", dash + 1) == std::string::npos)
        name.resize(dash);
    return name;
}

bool contains(const InputMethodGroup &group, const std::string &method) {
    const auto &items = group.inputMethodList();
    return std::any_of(items.begin(), items.end(), [&](const auto &item) {
        return item.name() == method;
    });
}

struct Applying {
    bool &flag;
    explicit Applying(bool &value) : flag(value) { flag = true; }
    ~Applying() { flag = false; }
};
} // namespace

InputPolicy::InputPolicy(Instance *instance) : instance_(instance) {
    readAsIni(config_, configFile);
    auto watch = [this](EventType type, auto callback) {
        handlers_.push_back(instance_->watchEvent(type, EventWatcherPhase::PreInputMethod, callback));
    };
    watch(EventType::InputContextFocusIn, [this](Event &event) {
        apply(static_cast<InputContextEvent &>(event).inputContext());
    });
    watch(EventType::InputContextSwitchInputMethod, [this](Event &event) {
        switched(static_cast<InputContextSwitchInputMethodEvent &>(event));
    });
    watch(EventType::InputContextCapabilityChanged, [this](Event &event) {
        auto *ic = static_cast<InputContextEvent &>(event).inputContext();
        if (ic->hasFocus()) apply(ic);
    });
    watch(EventType::InputMethodGroupChanged, [this](Event &) { reconcile(); });
    watch(EventType::GlobalConfigReloaded, [this](Event &) { reconcile(); });
    watch(EventType::InputContextKeyEvent, [this](Event &event) {
        auto &key = static_cast<KeyEvent &>(event);
        if (!supported() || !fixed(key.inputContext())) return;
        apply(key.inputContext());
        // Pass keys directly to Emacs. This skips Fcitx hotkeys and engines,
        // including modifier-only triggers, without consuming Emacs commands.
        key.filter();
    });
    reconcile();
}

bool InputPolicy::supported() const {
    const auto &group = instance_->inputMethodManager().currentGroup();
    return instance_->globalConfig().shareInputState() == PropertyPropagatePolicy::No &&
           group.inputMethodList().size() > 1 &&
           group.inputMethodList().front().name() == english;
}

bool InputPolicy::fixed(const InputContext *ic) const {
    const auto name = programName(ic->program());
    return !name.empty() && std::any_of(config_.fixedPrograms->begin(), config_.fixedPrograms->end(),
        [&](const auto &rule) { return programName(rule) == name; });
}

bool InputPolicy::restricted(const InputContext *ic) const {
    return ic->capabilityFlags().testAny(CapabilityFlags{CapabilityFlag::Password, CapabilityFlag::Disable});
}

InputPolicy::SharedState &InputPolicy::state() {
    const auto &group = instance_->inputMethodManager().currentGroup();
    auto &saved = states_[group.name()];
    if (!contains(group, saved.method)) saved.method = english;
    if (!contains(group, saved.alternate) || saved.alternate == english)
        saved.alternate = group.defaultInputMethod();
    return saved;
}

void InputPolicy::apply(InputContext *ic) {
    if (applying_ || !ic || !supported() || restricted(ic)) return;
    auto &saved = state();
    const auto method = fixed(ic) ? std::string(english) : saved.method;
    Applying guard(applying_);
    instance_->setCurrentInputMethod(ic, method, true);
}

void InputPolicy::switched(InputContextSwitchInputMethodEvent &event) {
    if (applying_ || !supported()) return;
    auto *ic = event.inputContext();
    // Password fields and group transitions are not user language choices.
    if (restricted(ic) || event.reason() == InputMethodSwitchedReason::CapabilityChanged ||
        event.reason() == InputMethodSwitchedReason::GroupChange) return;
    auto &saved = state();
    if (fixed(ic)) {
        // SetCurrentIM (tray/panel/D-Bus) changes the group's default even with
        // ShareInputState=No. Restore that too, preserving trigger-key behavior.
        Applying guard(applying_);
        instance_->setCurrentInputMethod(ic, english, true);
        if (contains(instance_->inputMethodManager().currentGroup(), saved.alternate))
            instance_->inputMethodManager().setDefaultInputMethod(saved.alternate);
        return;
    }
    if (!ic->hasFocus() && ic != instance_->mostRecentInputContext()) return;
    saved.method = instance_->inputMethod(ic);
    if (saved.method != english) saved.alternate = saved.method;
    // Also cover simultaneous focused contexts on separate focus groups.
    instance_->inputContextManager().foreachFocused([&](InputContext *other) {
        if (other != ic) apply(other);
        return true;
    });
}

void InputPolicy::reconcile() {
    instance_->inputContextManager().foreachFocused([this](InputContext *ic) {
        apply(ic);
        return true;
    });
}

void InputPolicy::reloadConfig() {
    config_.fixedPrograms.reset();
    readAsIni(config_, configFile);
    reconcile();
}

void InputPolicy::setConfig(const RawConfig &config) {
    config_.load(config, true);
    safeSaveAsIni(config_, configFile);
    reconcile();
}
} // namespace xfce_hangul
