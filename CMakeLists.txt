cmake_minimum_required(VERSION 3.16)
project(xfce-xkb-hangul VERSION 0.2.0 LANGUAGES C)
include(GNUInstallDirs)
include(CTest)
set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
option(BUILD_PANEL "Build the GTK3 Xfce panel module" ON)

find_package(PkgConfig REQUIRED)
pkg_check_modules(MODEL REQUIRED IMPORTED_TARGET gio-2.0 gdk-pixbuf-2.0)
add_library(fcitx-model STATIC panel/fcitx-keyboard.c panel/xkb-util.c)
set_target_properties(fcitx-model PROPERTIES POSITION_INDEPENDENT_CODE ON)
target_include_directories(fcitx-model PUBLIC panel)
target_link_libraries(fcitx-model PUBLIC PkgConfig::MODEL)
target_compile_definitions(fcitx-model PRIVATE DATADIR="${CMAKE_INSTALL_FULL_DATADIR}"
                           FLAGSRELDIR="xfce4/fcitx-indicator/flags")
if(BUILD_PANEL)
  pkg_check_modules(PANEL REQUIRED IMPORTED_TARGET libxfce4panel-2.0>=4.16
    libxfce4ui-2>=4.16 libxfce4util-1.0 libxfconf-0 gtk+-x11-3.0 x11 libnotify)
  add_library(fcitx-indicator MODULE panel/xkb-plugin.c panel/xkb-dialog.c panel/xkb-cairo.c
              panel/xkb-modifier.c panel/xkb-xfconf.c)
  target_link_libraries(fcitx-indicator PRIVATE fcitx-model PkgConfig::PANEL m)
  target_compile_definitions(fcitx-indicator PRIVATE VERSION_FULL="${PROJECT_VERSION}"
    COPYRIGHT_YEAR="2025" GETTEXT_PACKAGE="xfce4-fcitx-indicator"
    LOCALEDIR="${CMAKE_INSTALL_FULL_LOCALEDIR}" HAVE_LIBNOTIFY=1)
  set(plugin_dir xfce4/panel/plugins)
  install(TARGETS fcitx-indicator DESTINATION ${CMAKE_INSTALL_LIBDIR}/${plugin_dir})
  install(FILES panel/fcitx-indicator.desktop DESTINATION ${CMAKE_INSTALL_DATADIR}/${plugin_dir})
  install(DIRECTORY panel/flags DESTINATION ${CMAKE_INSTALL_DATADIR}/xfce4/fcitx-indicator)
  install(FILES panel/xfce4-fcitx-indicator.svg DESTINATION ${CMAKE_INSTALL_DATADIR}/icons/hicolor/scalable/apps)
  find_package(Gettext REQUIRED)
  file(GLOB catalogs CONFIGURE_DEPENDS panel/po/*.po)
  foreach(catalog IN LISTS catalogs)
    get_filename_component(lang "${catalog}" NAME_WE)
    set(mo "${CMAKE_CURRENT_BINARY_DIR}/locale/${lang}/xfce4-fcitx-indicator.mo")
    add_custom_command(OUTPUT "${mo}" COMMAND ${CMAKE_COMMAND} -E make_directory
      "${CMAKE_CURRENT_BINARY_DIR}/locale/${lang}" COMMAND "${GETTEXT_MSGFMT_EXECUTABLE}"
      -o "${mo}" "${catalog}" DEPENDS "${catalog}" VERBATIM)
    list(APPEND translations "${mo}")
    install(FILES "${mo}" DESTINATION "${CMAKE_INSTALL_LOCALEDIR}/${lang}/LC_MESSAGES")
  endforeach()
  add_custom_target(catalogs ALL DEPENDS ${translations})
endif()

install(PROGRAMS scripts/xfce-xkb-hangul DESTINATION ${CMAKE_INSTALL_BINDIR})
install(FILES LICENSE README.md panel/COPYING panel/AUTHORS panel/UPSTREAM.md
        DESTINATION ${CMAKE_INSTALL_DATADIR}/doc/xfce-xkb-hangul)
if(BUILD_TESTING)
  find_package(Python3 3.9 COMPONENTS Interpreter REQUIRED)
  foreach(suite IN ITEMS setup packaging)
    add_test(NAME ${suite} COMMAND ${Python3_EXECUTABLE} -m unittest discover
             -s ${CMAKE_CURRENT_SOURCE_DIR}/tests -p test_${suite}.py)
  endforeach()
  add_executable(test-controller tests/test-controller.c)
  target_link_libraries(test-controller PRIVATE fcitx-model)
  add_test(NAME controller COMMAND test-controller)
  set_tests_properties(controller PROPERTIES TIMEOUT 25)
endif()
