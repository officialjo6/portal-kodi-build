#!/usr/bin/env python3
"""Adopt UIScene in Kodi 21.3 iOS (needed for SDK 27 apps). Usage: apply_scene_patch.py <kodi-source-root>. Asserts every edit."""
import sys
from pathlib import Path

root = Path(sys.argv[1])
ios = root / 'xbmc/platform/darwin/ios'


def edit(path, old, new, count=1):
    text = path.read_bytes().decode()
    assert text.count(old) == count, f'{path}: expected {count} of {old[:60]!r}, found {text.count(old)}'
    path.write_bytes(text.replace(old, new).encode())


# --- XBMCController: the window is created from the connected UIWindowScene
c = ios / 'XBMCController.h'
edit(c, '- (id)   initWithFrame:(CGRect)frame withScreen:(UIScreen *)screen;',
     '- (id)   initWithFrame:(CGRect)frame withScreen:(UIScreen *)screen windowScene:(UIWindowScene *)scene;')
c = ios / 'XBMCController.mm'
edit(c, '- (id)initWithFrame:(CGRect)frame withScreen:(UIScreen *)screen\n',
     '- (id)initWithFrame:(CGRect)frame withScreen:(UIScreen *)screen windowScene:(UIWindowScene *)scene\n')
edit(c, '''  m_window = [[UIWindow alloc] initWithFrame:frame];
  [m_window setRootViewController:self];
  m_window.screen = screen;
''', '''  if (scene)
  {
    // UIScene lifecycle: the window belongs to the scene and takes its size from it
    m_window = [[UIWindow alloc] initWithWindowScene:scene];
    m_window.frame = scene.coordinateSpace.bounds;
  }
  else
  {
    m_window = [[UIWindow alloc] initWithFrame:frame];
    m_window.screen = screen;
  }
  [m_window setRootViewController:self];
''')
edit(c, '  m_window.screen = screen;\n  [view setFrame:m_window.frame];',
     '  if (!m_window.windowScene)\n    m_window.screen = screen;\n  [view setFrame:m_window.frame];')

# --- App delegate: lifecycle handlers keep working on g_xbmcController; the scene delegate forwards to them
h = ios / 'XBMCApplication.h'
edit(h, '@interface XBMCApplicationDelegate : UIResponder <UIApplicationDelegate>\n@end',
     '@interface XBMCApplicationDelegate : UIResponder <UIApplicationDelegate>\n@end\n\n'
     '@interface XBMCSceneDelegate : UIResponder <UIWindowSceneDelegate>\n@property(nonatomic, strong) UIWindow* window;\n@end')
m = ios / 'XBMCApplication.mm'
edit(m, '@implementation XBMCApplicationDelegate\n{\n  XBMCController* m_xbmcController;\n}\n', '@implementation XBMCApplicationDelegate\n')
text = m.read_bytes().decode()
assert text.count('m_xbmcController') == 8, text.count('m_xbmcController')
text = text.replace('''  UIScreen *currentScreen = [UIScreen mainScreen];

  m_xbmcController = [[XBMCController alloc] initWithFrame: [currentScreen bounds] withScreen:currentScreen];
  [m_xbmcController startAnimation];
  [self registerScreenNotifications:YES];
''', '''
  // the controller and its window are created in -[XBMCSceneDelegate scene:willConnectToSession:options:]
  [self registerScreenNotifications:YES];
''').replace('m_xbmcController', 'g_xbmcController')
assert 'm_xbmcController' not in text
scene = r'''
@implementation XBMCSceneDelegate

- (void)scene:(UIScene*)scene willConnectToSession:(UISceneSession*)session options:(UISceneConnectionOptions*)connectionOptions
{
  PRINT_SIGNATURE();

  if (![scene isKindOfClass:UIWindowScene.class] || g_xbmcController)
    return;

  UIWindowScene* windowScene = static_cast<UIWindowScene*>(scene);
  XBMCController* controller = [[XBMCController alloc] initWithFrame:windowScene.coordinateSpace.bounds
                                                          withScreen:windowScene.screen
                                                         windowScene:windowScene];
  self.window = controller.view.window;
  [controller startAnimation];
}

// Scene events go to the handlers Kodi already uses for the classic app lifecycle.
- (XBMCApplicationDelegate*)appDelegate
{
  return static_cast<XBMCApplicationDelegate*>(UIApplication.sharedApplication.delegate);
}

- (void)sceneDidBecomeActive:(UIScene*)scene
{
  [self.appDelegate applicationDidBecomeActive:UIApplication.sharedApplication];
}

- (void)sceneWillResignActive:(UIScene*)scene
{
  [self.appDelegate applicationWillResignActive:UIApplication.sharedApplication];
}

- (void)sceneDidEnterBackground:(UIScene*)scene
{
  [self.appDelegate applicationDidEnterBackground:UIApplication.sharedApplication];
}

- (void)sceneWillEnterForeground:(UIScene*)scene
{
  [self.appDelegate applicationWillEnterForeground:UIApplication.sharedApplication];
}

@end

'''
marker = '\nstatic void SigPipeHandler'
assert text.count(marker) == 1
m.write_bytes(text.replace(marker, scene + marker).encode())

# --- Info.plist: scene manifest (single window scene, no multiple windows)
edit(ios / 'Info.plist.in', '\t<key>CFBundleVersion</key>', '''\t<key>UIApplicationSceneManifest</key>
	<dict>
		<key>UIApplicationSupportsMultipleScenes</key>
		<false/>
		<key>UISceneConfigurations</key>
		<dict>
			<key>UIWindowSceneSessionRoleApplication</key>
			<array>
				<dict>
					<key>UISceneConfigurationName</key>
					<string>Default Configuration</string>
					<key>UISceneDelegateClassName</key>
					<string>XBMCSceneDelegate</string>
				</dict>
			</array>
		</dict>
	</dict>
	<key>CFBundleVersion</key>''')

# --- Deployment target 12 -> 15
edit(root / 'tools/depends/configure.ac', '            target_minver="12.0"', '            target_minver="15.0"')
print('scene patch applied')

# --- Toolchain fixes for Xcode 27 (build-only, no effect on the app)
# Native CMake 3.26.4 does not compile against SDK 27's curl headers with --system-curl; use its bundled curl.
edit(root / 'tools/depends/native/cmake/Makefile', 'CONFIGURE=./bootstrap --prefix=$(NATIVEPREFIX) --system-curl', 'CONFIGURE=./bootstrap --prefix=$(NATIVEPREFIX)')
# zlib 1.2.13 defines fdopen() as NULL on Apple platforms, which clashes with SDK 27's <stdio.h>; include it first.
edit(root / 'tools/depends/native/zlib/Makefile', 'CFLAGS="$(NATIVE_CFLAGS)" ./configure', 'CFLAGS="$(NATIVE_CFLAGS) -include stdio.h" ./configure')
# libpng 1.6.37 (native tool build) includes the long-gone <fp.h> on Apple platforms.
edit(root / 'tools/depends/native/libpng/Makefile', '$(TARBALLS_LOCATION)/$(ARCHIVE)\n',
     "$(TARBALLS_LOCATION)/$(ARCHIVE)\n\tcd $(PLATFORM); perl -pi -e 's/^\\s*#\\s*include\\s*<fp\\.h>/#include <math.h>/' pngpriv.h\n")
# cmake's bundled zlib has the same fdopen clash as the zlib above.
edit(root / 'tools/depends/native/cmake/Makefile', 'CFLAGS="$(NATIVE_CFLAGS)" \\', 'CFLAGS="$(NATIVE_CFLAGS) -include stdio.h" \\')
# Target libpng 1.6.37: same <fp.h> problem.
edit(root / 'tools/depends/target/libpng/Makefile', '$(TARBALLS_LOCATION)/$(ARCHIVE)\n',
     "$(TARBALLS_LOCATION)/$(ARCHIVE)\n\tcd $(PLATFORM); perl -pi -e 's/^\\s*#\\s*include\\s*<fp\\.h>/#include <math.h>/' pngpriv.h\n")
# libffi 3.4.2's arm64 assembly is rejected by clang 21 ("invalid CFI advance_loc expression"); 3.4.6 builds. The tarball ships in deps/.
edit(root / 'tools/depends/target/libffi/LIBFFI-VERSION', 'VERSION=3.4.2', 'VERSION=3.4.6')
edit(root / 'tools/depends/target/libffi/LIBFFI-VERSION',
     'SHA512=31bad35251bf5c0adb998c88ff065085ca6105cf22071b9bd4b5d5d69db4fadf16cadeec9baca944c4bb97b619b035bb8279de8794b922531fddeb0779eb7fb1',
     'SHA512=033d2600e879b83c6bce0eb80f69c5f32aa775bf2e962c9d39fbd21226fa19d1e79173d8eaa0d0157014d54509ea73315ad86842356fc3a303c0831c94c6ab39')
# Assemble .S files (libffi) with clang directly; Kodi's gas-preprocessor.pl mangles the CFI directives for clang 21.
edit(root / 'tools/depends/target/config.site.in', '''export CCAS="--tag CC @prefix@/@tool_dir@/bin/gas-preprocessor.pl @CCACHE@ @CC@ -arch @use_cpu@"''',
     '''export CCAS="--tag CC @CCACHE@ @CC@ -arch @use_cpu@"''')
# harfbuzz 8.3.0: meson finds sincosf in libSystem but SDK 27's headers do not declare it; use the sinf/cosf branch.
edit(root / 'tools/depends/target/harfbuzz/Makefile', '$(TARBALLS_LOCATION)/$(ARCHIVE)\n',
     "$(TARBALLS_LOCATION)/$(ARCHIVE)\n\tcd $(PLATFORM); perl -pi -e 's/^#ifdef HAVE_SINCOSF/#if 0/' src/OT/glyf/VarCompositeGlyph.hh\n")
# libffi's arm64 sysv.S: clang 21 rejects its CFI after the pointer-auth signing macro ("invalid CFI advance_loc expression").
# Build without CFI pseudo-ops (only affects unwinding through libffi frames, not ctypes calls/callbacks).
edit(root / 'tools/depends/target/libffi/Makefile', 'CONFIGURE= ./configure --prefix=$(PREFIX)', 'CONFIGURE= ./configure gcc_cv_as_cfi_pseudo_op=no --prefix=$(PREFIX)')
# Xcode 27 rejects an iOS deployment target of 11.0 in the generated project.
edit(root / 'tools/depends/target/Toolchain.cmake.in', 'CMAKE_XCODE_ATTRIBUTE_IPHONEOS_DEPLOYMENT_TARGET 11.0', 'CMAKE_XCODE_ATTRIBUTE_IPHONEOS_DEPLOYMENT_TARGET 15.0')
