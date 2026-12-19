#!/bin/sh
# Checks the built app against what Portal's build.py and mobile_rotation.py need. Exits non-zero on any miss.
APP="$1"; BIN="$APP/Kodi"; fail=0
need() { if "$@" >/dev/null 2>&1; then echo "ok   $*"; else echo "FAIL $*"; fail=1; fi; }
plutil -p "$APP/Info.plist"
vtool -show-build "$BIN" | head -12
lipo -info "$BIN"
need test -f "$APP/LaunchScreen.storyboardc/Info.plist"
need test -f "$APP/applaunch_screen.png"
need test -d "$APP/AppData/AppHome/addons"
need test -f "$APP/AppIcon60x60@2x.png"
for kv in CFBundleShortVersionString:21.3 CFBundleIdentifier:org.xbmc.kodi-ios UIFileSharingEnabled:true UILaunchStoryboardName:LaunchScreen; do
  k=${kv%%:*}; v=${kv#*:}
  [ "$(plutil -extract "$k" raw "$APP/Info.plist")" = "$v" ] && echo "ok   $k=$v" || { echo "FAIL $k"; fail=1; }
done
need plutil -extract UIApplicationSceneManifest.UISceneConfigurations.UIWindowSceneSessionRoleApplication.0.UISceneDelegateClassName raw "$APP/Info.plist"
SYMS=$(nm -gU "$BIN")
for s in g_xbmcController _ZN14CServiceBroker12GetWinSystemEv _ZNK14CWinSystemBase13GetGfxContextEv _ZN16CDisplaySettings11GetInstanceEv \
  _ZN16CDisplaySettings17GetResolutionInfoE10RESOLUTION _ZN15CGraphicContext18SetVideoResolutionE10RESOLUTIONb _ZNK15CGraphicContext18GetVideoResolutionEv \
  _ZN14CWinSystemBase23UpdateDesktopResolutionER15RESOLUTION_INFORKNSt3__112basic_stringIcNS2_11char_traitsIcEENS2_9allocatorIcEEEEiifj; do
  echo "$SYMS" | grep -q " _\{0,1\}$s\$" && echo "ok   export $s" || { echo "$SYMS" | grep -q "$s" && echo "ok   export $s" || { echo "FAIL export $s"; fail=1; }; }
done
for c in XBMCController IOSEAGLView XBMCSceneDelegate XBMCApplicationDelegate; do
  nm "$BIN" | grep -q "_OBJC_CLASS_\$_$c\$" && echo "ok   class $c" || { echo "FAIL class $c"; fail=1; }
done
exit $fail
