// SPDX-License-Identifier: GPL-3.0-only
#include "input-policy.h"
#include <cstdlib>
#include <iostream>
#include <fcitx-utils/eventdispatcher.h>
#include <fcitx/addonfactory.h>
#include <fcitx/addonmanager.h>
#include <fcitx/focusgroup.h>
#include <fcitx/inputcontext.h>
#include <fcitx/inputcontextmanager.h>
#include <fcitx/inputmethodengine.h>
#include <fcitx/inputmethodgroup.h>
#include <fcitx/inputmethodmanager.h>

using namespace fcitx;
void check(bool value, const char *message) {
    if (!value) { std::cerr << message << '\n'; std::abort(); }
}

class Engine : public InputMethodEngine {
    std::vector<InputMethodEntry> listInputMethods() override {
        std::vector<InputMethodEntry> entries;
        for (auto name : {"keyboard-us", "keyboard-ru", "hangul"})
            entries.emplace_back(name, name, "", "policy-test-engine");
        return entries;
    }
    void keyEvent(const InputMethodEntry &, KeyEvent &) override {}
};
class EngineFactory : public AddonFactory {
    AddonInstance *create(AddonManager *) override { return new Engine; }
};
class Context : public InputContext {
public:
    Context(InputContextManager &manager, FocusGroup &group, const std::string &program)
        : InputContext(manager, program) { setFocusGroup(&group); created(); }
    ~Context() { destroy(); }
    const char *frontend() const override { return "policy-test"; }
    void commitStringImpl(const std::string &) override {}
    void deleteSurroundingTextImpl(int, unsigned int) override {}
    void forwardKeyImpl(const ForwardKeyEvent &) override {}
    void updatePreeditImpl() override {}
};

int main() {
    char name[] = "test-input-policy", disable[] = "--disable=all";
    char enable[] = "--enable=policy-test-engine,xfce-input-policy";
    char *argv[] = {name, disable, enable};
    Instance instance(3, argv);
    EngineFactory factory;
    StaticAddonRegistry registry{{"policy-test-engine", &factory}};
    instance.addonManager().registerDefaultLoader(&registry);
    instance.eventDispatcher().schedule([&] {
        check(instance.inputMethodManager().currentGroup().inputMethodList().size() == 3, "three methods loaded");
        auto *policy = instance.addonManager().addon("xfce-input-policy");
        check(policy != nullptr, "shared-library addon loaded through Fcitx");
        FocusGroup group("x11:test", instance.inputContextManager());
        Context browser(instance.inputContextManager(), group, "firefox");
        Context terminal(instance.inputContextManager(), group, "xfce4-terminal");
        Context emacs(instance.inputContextManager(), group, "/usr/bin/emacs-30.2");
        auto expect = [&](Context &context, const char *method) {
            std::cerr << context.program() << " -> " << instance.inputMethod(&context) << " (expected " << method << ")\n";
            check(instance.inputMethod(&context) == method, method);
        };
        auto cycle = [&](Context &context) {
            KeyEvent press(&context, Key("Super+space"), false);
            context.keyEvent(press);
            KeyEvent release(&context, Key("Super+space"), true);
            context.keyEvent(release);
        };

        browser.focusIn();
        expect(browser, "keyboard-us");
        cycle(browser);
        expect(browser, "keyboard-ru");
        emacs.focusIn();
        expect(emacs, "keyboard-us");
        cycle(emacs);
        expect(emacs, "keyboard-us");
        // Public SetCurrentIM path used by D-Bus, panel menu and scrolling.
        instance.setCurrentInputMethod("hangul");
        expect(emacs, "keyboard-us");
        check(instance.inputMethodManager().currentGroup().defaultInputMethod() == "keyboard-ru", "Emacs preserved alternate");
        emacs.focusOut(); // menu temporarily takes focus
        instance.setCurrentInputMethod("hangul");
        expect(emacs, "keyboard-us");
        terminal.focusIn();
        expect(terminal, "keyboard-ru");
        cycle(terminal);
        expect(terminal, "hangul");
        browser.focusIn();
        expect(browser, "hangul");
        emacs.focusIn();
        instance.setCurrentInputMethod("keyboard-ru");
        expect(emacs, "keyboard-us");
        browser.focusIn();
        expect(browser, "hangul");
        // New windows join the shared state.
        Context newer(instance.inputContextManager(), group, "mousepad");
        newer.focusIn();
        expect(newer, "hangul");
        newer.setCapabilityFlags(CapabilityFlag::Password);
        expect(newer, "keyboard-us");
        terminal.focusIn();
        expect(terminal, "hangul");
        newer.focusIn();
        newer.setCapabilityFlags(CapabilityFlags{});
        expect(newer, "hangul");
        instance.reloadConfig();
        expect(newer, "hangul");
        cycle(newer);
        expect(newer, "keyboard-us");
        emacs.focusIn();
        instance.setCurrentInputMethod("keyboard-ru");
        terminal.focusIn();
        expect(terminal, "keyboard-us");
        // Matching is exact: unknown identities remain shared.
        Context unknown(instance.inputContextManager(), group, "");
        unknown.focusIn();
        instance.setCurrentInputMethod("hangul");
        Context similarlyNamed(instance.inputContextManager(), group, "emacs-notes");
        similarlyNamed.focusIn();
        expect(similarlyNamed, "hangul");
        Context gtkEmacs(instance.inputContextManager(), group, "Emacs");
        gtkEmacs.focusIn();
        expect(gtkEmacs, "keyboard-us");
        KeyEvent command(&gtkEmacs, Key("Control+x"), false);
        check(!gtkEmacs.keyEvent(command), "Emacs command must not be consumed");
        // Removing a selected language must fall back to English.
        auto updated = instance.inputMethodManager().currentGroup();
        updated.inputMethodList().pop_back();
        instance.inputMethodManager().setGroup(std::move(updated));
        browser.focusIn();
        expect(browser, "keyboard-us");
        browser.focusOut();
        // Drain UI updates while the synthetic frontend's contexts still live.
        instance.flushUI();
        instance.exit();
        std::cout << "Passed: real Fcitx core, focus, hotkeys, public selection, password, reload and group edit\n";
    });
    return instance.exec();
}
