/* SPDX-License-Identifier: GPL-3.0-only
 * Fcitx5 implementation of the keyboard model used by the Xfce panel UI. */
#include <gio/gio.h>
#include <string.h>
#include "xkb-keyboard.h"
#include "xkb-util.h"

#define SERVICE "org.fcitx.Fcitx5"
#define OBJECT "/controller"
#define CONTROLLER "org.fcitx.Fcitx.Controller1"
#define GROUP_REPLY "(sssa{sv}a(sssssssbsa{sv}))"
#define GROUP_REFRESH_INTERVAL (G_TIME_SPAN_SECOND)

typedef struct {
    gchar *id, *name, *country, *language;
    GdkPixbuf *flag, *tooltip;
} Method;

struct _XkbKeyboard {
    GObject parent;
    GPtrArray *methods;
    GVariant *group_items;
    gchar *active, *requested, *owner;
    GDBusConnection *bus;
    GCancellable *cancel;
    gint64 next_group_refresh;
    guint watch, timer, signal, selection, acknowledged_selection;
    gboolean reading, listing, need_list;
};

struct _XkbKeyboardClass { GObjectClass parent; };
G_DEFINE_TYPE (XkbKeyboard, xkb_keyboard, G_TYPE_OBJECT)
static guint changed;

static void method_free (gpointer ptr)
{
    Method *m = ptr;
    g_free (m->id);
    g_free (m->name);
    g_free (m->country);
    g_free (m->language);
    g_clear_object (&m->flag);
    g_clear_object (&m->tooltip);
    g_free (m);
}

static gchar *first_code (const gchar *s)
{
    return g_ascii_strdown (s, strcspn (s, "-_"));
}

static Method *method_new (GVariant *entry)
{
    const gchar *id, *name, *lang;
    g_variant_get_child (entry, 0, "&s", &id);
    g_variant_get_child (entry, 1, "&s", &name);
    g_variant_get_child (entry, 5, "&s", &lang);
    Method *m = g_new0 (Method, 1);
    m->id = g_strdup (id);
    m->name = g_strdup (*name ? name : id);
    m->language = first_code (*lang ? lang : "IM");
    if (g_str_equal (id, "hangul"))
        m->country = g_strdup ("kr");
    else if (g_str_has_prefix (id, "keyboard-"))
        m->country = first_code (id + strlen ("keyboard-"));
    else
        m->country = g_strdup (m->language);

    if (*m->country && strspn (m->country, "abcdefghijklmnopqrstuvwxyz") == strlen (m->country)) {
        g_autofree gchar *path = xkb_util_get_flag_filename (m->country);
        m->flag = gdk_pixbuf_new_from_file_at_scale (path, 256, 192, TRUE, NULL);
        if (m->flag)
            m->tooltip = gdk_pixbuf_scale_simple (m->flag, 30, 22, GDK_INTERP_BILINEAR);
    }
    return m;
}

static int index_of (XkbKeyboard *self, const gchar *id)
{
    for (guint i = 0; i < self->methods->len; i++) {
        Method *m = g_ptr_array_index (self->methods, i);
        if (g_strcmp0 (m->id, id) == 0)
            return (int)i;
    }
    return -1;
}

static Method *at (XkbKeyboard *self, int index)
{
    if (index == -1)
        index = index_of (self, self->active);
    return index >= 0 && (guint)index < self->methods->len
        ? g_ptr_array_index (self->methods, index) : NULL;
}

typedef enum { READ_CURRENT, READ_GROUP, SELECT_IM } Operation;
typedef struct {
    GWeakRef model;
    GCancellable *generation;
    Operation operation;
    guint selection;
} Request;

static gboolean refresh (gpointer data);

static void reply_ready (GObject *source, GAsyncResult *result, gpointer data)
{
    Request *r = data;
    XkbKeyboard *self = g_weak_ref_get (&r->model);
    g_autoptr(GError) error = NULL;
    g_autoptr(GVariant) reply = g_dbus_connection_call_finish (G_DBUS_CONNECTION (source), result, &error);
    if (!self || self->cancel != r->generation || g_error_matches (error, G_IO_ERROR, G_IO_ERROR_CANCELLED))
        goto done;

    if (r->operation == SELECT_IM) {
        if (r->selection == self->selection) {
            if (reply)
                self->acknowledged_selection = r->selection;
            else
                g_clear_pointer (&self->requested, g_free);
            refresh (self);
        }
        if (error) g_warning ("Fcitx5 SetCurrentIM: %s", error->message);
    } else if (r->operation == READ_CURRENT) {
        const gchar *id = NULL;
        self->reading = FALSE;
        if (reply) {
            g_variant_get (reply, "(&s)", &id);
            /* A read started before the latest selection was acknowledged can
             * still return the previous method. Keep cycling from the request. */
            if (r->selection == self->selection)
                g_clear_pointer (&self->requested, g_free);
        }
        if (g_strcmp0 (id, self->active) != 0) {
            g_free (self->active);
            self->active = g_strdup (id);
            if (id && *id && index_of (self, id) < 0) self->need_list = TRUE;
            g_signal_emit (self, changed, 0, FALSE);
        }
    } else {
        self->listing = FALSE;
        if (reply) {
            g_autoptr(GVariant) items = g_variant_get_child_value (reply, 4);
            if (self->group_items && g_variant_equal (self->group_items, items))
                goto done;
            g_clear_pointer (&self->group_items, g_variant_unref);
            self->group_items = g_variant_ref (items);
            g_ptr_array_set_size (self->methods, 0);
            for (gsize i = 0; i < g_variant_n_children (items); i++) {
                g_autoptr(GVariant) item = g_variant_get_child_value (items, i);
                g_ptr_array_add (self->methods, method_new (item));
            }
            g_signal_emit (self, changed, 0, TRUE);
        }
    }

done:
    g_clear_object (&self);
    g_object_unref (r->generation);
    g_weak_ref_clear (&r->model);
    g_free (r);
}

static void call (XkbKeyboard *self, Operation op, const gchar *method,
                  GVariant *args, const GVariantType *type)
{
    Request *r = g_new0 (Request, 1);
    g_weak_ref_init (&r->model, self);
    r->generation = g_object_ref (self->cancel);
    r->operation = op;
    r->selection = op == READ_CURRENT ? self->acknowledged_selection : self->selection;
    g_dbus_connection_call (self->bus, self->owner, OBJECT, CONTROLLER, method, args,
                            type, G_DBUS_CALL_FLAGS_NO_AUTO_START, 2000,
                            self->cancel, reply_ready, r);
}

static gboolean refresh (gpointer data)
{
    XkbKeyboard *self = data;
    gint64 now = g_get_monotonic_time ();
    /* Fcitx can edit a group without emitting the signal or changing the active method. */
    if (!self->listing && (self->need_list || now >= self->next_group_refresh)) {
        self->need_list = FALSE;
        self->listing = TRUE;
        self->next_group_refresh = now + GROUP_REFRESH_INTERVAL;
        call (self, READ_GROUP, "FullInputMethodGroupInfo", g_variant_new ("(s)", ""),
              G_VARIANT_TYPE (GROUP_REPLY));
    }
    if (!self->reading) {
        self->reading = TRUE;
        call (self, READ_CURRENT, "CurrentInputMethod", NULL, G_VARIANT_TYPE ("(s)"));
    }
    return G_SOURCE_CONTINUE;
}

static void group_changed (GDBusConnection *bus, const gchar *sender, const gchar *path,
                           const gchar *interface, const gchar *name, GVariant *args, gpointer data)
{
    XkbKeyboard *self = data;
    self->need_list = TRUE;
    refresh (self);
}

static void disconnect_owner (XkbKeyboard *self)
{
    if (self->timer) g_source_remove (self->timer);
    if (self->signal) g_dbus_connection_signal_unsubscribe (self->bus, self->signal);
    if (self->cancel) g_cancellable_cancel (self->cancel);
    self->timer = self->signal = 0;
    self->reading = self->listing = FALSE;
    g_clear_object (&self->cancel);
    g_clear_object (&self->bus);
    g_clear_pointer (&self->owner, g_free);
    g_clear_pointer (&self->active, g_free);
    g_clear_pointer (&self->requested, g_free);
    g_clear_pointer (&self->group_items, g_variant_unref);
    g_ptr_array_set_size (self->methods, 0);
}

static void appeared (GDBusConnection *bus, const gchar *name, const gchar *owner, gpointer data)
{
    XkbKeyboard *self = data;
    self->owner = g_strdup (owner);
    self->bus = g_object_ref (bus);
    self->cancel = g_cancellable_new ();
    self->signal = g_dbus_connection_signal_subscribe (bus, owner, CONTROLLER,
            "InputMethodGroupsChanged", OBJECT, NULL, G_DBUS_SIGNAL_FLAGS_NONE, group_changed, self, NULL);
    self->need_list = TRUE;
    refresh (self);
    self->timer = g_timeout_add (300, refresh, self);
}

static void vanished (GDBusConnection *bus, const gchar *name, gpointer data)
{
    XkbKeyboard *self = data;
    disconnect_owner (self);
    g_signal_emit (self, changed, 0, TRUE);
}

static void xkb_keyboard_finalize (GObject *object)
{
    XkbKeyboard *self = XKB_KEYBOARD (object);
    g_bus_unwatch_name (self->watch);
    disconnect_owner (self);
    g_ptr_array_unref (self->methods);
    G_OBJECT_CLASS (xkb_keyboard_parent_class)->finalize (object);
}

static void xkb_keyboard_class_init (XkbKeyboardClass *klass)
{
    G_OBJECT_CLASS (klass)->finalize = xkb_keyboard_finalize;
    changed = g_signal_new ("state-changed", G_TYPE_FROM_CLASS (klass), G_SIGNAL_RUN_LAST,
                            0, NULL, NULL, NULL, G_TYPE_NONE, 1, G_TYPE_BOOLEAN);
}

static void xkb_keyboard_init (XkbKeyboard *self)
{
    self->methods = g_ptr_array_new_with_free_func (method_free);
    self->watch = g_bus_watch_name (G_BUS_TYPE_SESSION, SERVICE, G_BUS_NAME_WATCHER_FLAGS_NONE,
                                     appeared, vanished, self, NULL);
}

XkbKeyboard *xkb_keyboard_new (void) { return g_object_new (TYPE_XKB_KEYBOARD, NULL); }
gboolean xkb_keyboard_get_initialized (XkbKeyboard *self) { return self->methods->len > 0; }
gint xkb_keyboard_get_group_count (XkbKeyboard *self) { return self->methods->len; }
guint xkb_keyboard_get_max_group_count (XkbKeyboard *self) { return self->methods->len; }
gint xkb_keyboard_get_current_group (XkbKeyboard *self) { return index_of (self, self->active); }

const gchar *xkb_keyboard_get_group_name (XkbKeyboard *self, XkbDisplayName style, gint group)
{
    Method *m = at (self, group);
    if (!m) return "—";
    return style == DISPLAY_NAME_LANGUAGE ? m->language : m->country;
}

gchar *xkb_keyboard_get_pretty_layout_name (XkbKeyboard *self, gint group)
{
    Method *m = at (self, group);
    return m ? m->name : "Fcitx 5 —";
}

gint xkb_keyboard_get_variant_index (XkbKeyboard *self, XkbDisplayName style, gint group)
{
    if (group == -1) group = xkb_keyboard_get_current_group (self);
    const gchar *name = xkb_keyboard_get_group_name (self, style, group);
    int count = 0;
    for (int i = 0; i < group; i++)
        if (g_str_equal (xkb_keyboard_get_group_name (self, style, i), name)) count++;
    return count;
}

GdkPixbuf *xkb_keyboard_get_pixbuf (XkbKeyboard *self, gboolean tooltip, gint group)
{
    Method *m = at (self, group);
    if (!m) return NULL;
    return tooltip ? m->tooltip : m->flag;
}

gboolean xkb_keyboard_set_group (XkbKeyboard *self, gint index)
{
    Method *m = at (self, index);
    if (!m || !self->owner) return FALSE;
    g_free (self->requested);
    self->requested = g_strdup (m->id);
    self->selection++;
    call (self, SELECT_IM, "SetCurrentIM", g_variant_new ("(s)", m->id), G_VARIANT_TYPE_UNIT);
    return TRUE;
}

static gboolean cycle (XkbKeyboard *self, int step)
{
    int n = self->methods->len;
    if (!n) return FALSE;
    int current = index_of (self, self->requested ? self->requested : self->active);
    if (current < 0) return xkb_keyboard_set_group (self, step > 0 ? 0 : n - 1);
    return xkb_keyboard_set_group (self, (current + n + step) % n);
}

gboolean xkb_keyboard_next_group (XkbKeyboard *self) { return cycle (self, 1); }
gboolean xkb_keyboard_prev_group (XkbKeyboard *self) { return cycle (self, -1); }
