/* Exercise the production keyboard model against a controller on a private bus. */
#include <gio/gio.h>
#include "xkb-keyboard.h"

static const gchar xml[] =
    "<node><interface name='org.fcitx.Fcitx.Controller1'>"
    "<method name='FullInputMethodGroupInfo'><arg type='s' direction='in'/>"
    "<arg type='s' direction='out'/><arg type='s' direction='out'/><arg type='s' direction='out'/>"
    "<arg type='a{sv}' direction='out'/><arg type='a(sssssssbsa{sv})' direction='out'/></method>"
    "<method name='CurrentInputMethod'><arg type='s' direction='out'/></method>"
    "<method name='SetCurrentIM'><arg type='s' direction='in'/></method>"
    "<signal name='InputMethodGroupsChanged'/></interface></node>";
static const char *ids[] = {"keyboard-us", "keyboard-ru", "hangul", "keyboard-gb"};
static const char *langs[] = {"en", "ru", "ko", "en"};
static int active, count = 3;
static gboolean delay_read;
static GDBusMethodInvocation *delayed_read;

static void dispatch (GDBusConnection *bus, const gchar *sender, const gchar *path,
                      const gchar *iface, const gchar *method, GVariant *args,
                      GDBusMethodInvocation *invocation, gpointer data)
{
    GVariant *reply = NULL;
    if (g_str_equal (method, "CurrentInputMethod")) {
        if (delay_read && active == 1) {
            delayed_read = invocation;
            return;
        }
        reply = g_variant_new ("(s)", ids[active]);
    } else if (g_str_equal (method, "SetCurrentIM")) {
        const gchar *id;
        g_variant_get (args, "(&s)", &id);
        int i = 0;
        while (i < count && !g_str_equal (id, ids[i])) i++;
        g_assert_cmpint (i, <, count);
        active = i;
    } else {
        GVariantBuilder list;
        g_variant_builder_init (&list, G_VARIANT_TYPE ("a(sssssssbsa{sv})"));
        for (int i = 0; i < count; i++)
            g_variant_builder_add (&list, "(sssssssbsa{sv})", ids[i], ids[i], "", "", "",
                                   langs[i], "", FALSE, "", NULL);
        reply = g_variant_new ("(sssa{sv}a(sssssssbsa{sv}))", "test", "hangul", "us",
                               NULL, &list);
    }
    g_dbus_method_invocation_return_value (invocation, reply);
}

static void expect_state (XkbKeyboard *model, int size, int index)
{
    gint64 deadline = g_get_monotonic_time () + 3 * G_TIME_SPAN_SECOND;
    while ((xkb_keyboard_get_current_group (model) != index ||
            xkb_keyboard_get_group_count (model) != size) && g_get_monotonic_time () < deadline) {
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_usleep (1000);
    }
    g_assert_cmpint (xkb_keyboard_get_group_count (model), ==, size);
    g_assert_cmpint (xkb_keyboard_get_current_group (model), ==, index);
}

int main (int argc, char **argv)
{
    g_test_init (&argc, &argv, NULL);
    GTestDBus *bus = g_test_dbus_new (G_TEST_DBUS_NONE);
    g_test_dbus_up (bus);
    GDBusConnection *conn = g_bus_get_sync (G_BUS_TYPE_SESSION, NULL, NULL);
    g_assert_nonnull (conn);
    GDBusNodeInfo *node = g_dbus_node_info_new_for_xml (xml, NULL);
    GDBusInterfaceVTable table = {.method_call = dispatch};
    guint object = g_dbus_connection_register_object (conn, "/controller", node->interfaces[0],
                                                       &table, NULL, NULL, NULL);
    g_assert_cmpuint (object, >, 0);
    XkbKeyboard *model = xkb_keyboard_new ();
    expect_state (model, 0, -1);
    guint owner = g_bus_own_name_on_connection (conn, "org.fcitx.Fcitx5", 0, NULL, NULL, NULL, NULL);
    expect_state (model, 3, 0);
    delay_read = TRUE;
    g_assert_true (xkb_keyboard_next_group (model));
    gint64 deadline = g_get_monotonic_time () + G_TIME_SPAN_SECOND;
    while (!delayed_read && g_get_monotonic_time () < deadline) {
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_usleep (1000);
    }
    g_assert_nonnull (delayed_read);
    g_assert_cmpint (xkb_keyboard_get_current_group (model), ==, 0);
    g_assert_true (xkb_keyboard_next_group (model));
    delay_read = FALSE;
    g_dbus_method_invocation_return_value (delayed_read, g_variant_new ("(s)", ids[active]));
    delayed_read = NULL;
    expect_state (model, 3, 2);

    active = 1; /* keyboard shortcut in a client */
    expect_state (model, 3, 1);
    g_assert_true (xkb_keyboard_set_group (model, 2));
    expect_state (model, 3, 2);
    g_assert_cmpstr (xkb_keyboard_get_group_name (model, DISPLAY_NAME_COUNTRY, -1), ==, "kr");
    g_assert_cmpstr (xkb_keyboard_get_group_name (model, DISPLAY_NAME_LANGUAGE, -1), ==, "ko");
    g_assert_true (xkb_keyboard_next_group (model));
    expect_state (model, 3, 0);
    g_assert_true (xkb_keyboard_prev_group (model));
    expect_state (model, 3, 2);
    count = 4;
    expect_state (model, 4, 2); /* Fcitx edits the group without a signal. */
    count = 3;
    g_dbus_connection_emit_signal (conn, NULL, "/controller", "org.fcitx.Fcitx.Controller1",
                                   "InputMethodGroupsChanged", NULL, NULL);
    expect_state (model, 3, 2);
    g_bus_unown_name (owner);
    expect_state (model, 0, -1);
    g_assert_false (xkb_keyboard_next_group (model));
    owner = g_bus_own_name_on_connection (conn, "org.fcitx.Fcitx5", 0, NULL, NULL, NULL, NULL);
    expect_state (model, 3, 2);
    g_object_unref (model);
    g_bus_unown_name (owner);
    g_dbus_connection_unregister_object (conn, object);
    g_dbus_node_info_unref (node);
    g_object_unref (conn);
    g_test_dbus_down (bus);
    g_object_unref (bus);
    return 0;
}
