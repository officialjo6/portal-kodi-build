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


# ===================== Round 2: sizing (UI shrinks to ~71%) and keyboard crash hardening =====================
ctl_h, ctl_m = ios / 'XBMCController.h', ios / 'XBMCController.mm'
gl_h, gl_m = ios / 'IOSEAGLView.h', ios / 'IOSEAGLView.mm'
win_h, win_m = root / 'xbmc/windowing/ios/WinSystemIOS.h', root / 'xbmc/windowing/ios/WinSystemIOS.mm'

# Don't pin the window to the connect-time scene size; a scene window follows its scene (fold/unfold) by itself.
edit(ctl_m, '    m_window = [[UIWindow alloc] initWithWindowScene:scene];\n    m_window.frame = scene.coordinateSpace.bounds;\n',
     '    m_window = [[UIWindow alloc] initWithWindowScene:scene];\n')

# --- GL view follows its superview (= window-sized controller view), not UIScreen/mode sizes
edit(gl_h, '- (void) setScreen:(UIScreen *)screen withFrameBufferResize:(BOOL)resize;',
     '- (void) setScreen:(UIScreen *)screen withFrameBufferResize:(BOOL)resize;\n- (void) resizeFrameBuffer;')
edit(gl_m, '''  auto frame = currentScreen.bounds;
  CAEAGLLayer *eaglLayer = (CAEAGLLayer *)[self layer];
  //allow a maximum framebuffer size of 1080p
  //needed for tvout on iPad3/4 and iphone4/5 and maybe AppleTV3
  if(frame.size.width * frame.size.height > 2073600)
    return;
  //resize the layer - ios will delay this
  //and call layoutSubviews when its done with resizing
  //so the real framebuffer resize is done there then ...
  if(framebufferWidth != frame.size.width ||
     framebufferHeight != frame.size.height )
  {
    framebufferResizeRequested = TRUE;
    [eaglLayer setFrame:frame];
  }
''', '''  // UIScene: the drawable is the size of the window-sized controller view, never the UIScreen/mode size
  CGRect frame = self.superview ? self.superview.bounds : (self.window ? self.window.bounds : currentScreen.bounds);
  if (frame.size.width <= 0 || frame.size.height <= 0)
    return;
  //allow a maximum framebuffer size of 1080p
  //needed for tvout on iPad3/4 and iphone4/5 and maybe AppleTV3
  if(frame.size.width * frame.size.height > 2073600)
    return;
  //resize the view - ios will delay the layer resize
  //and call layoutSubviews when its done with resizing
  //so the real framebuffer resize is done there then ...
  CGFloat scale = self.contentScaleFactor > 0 ? self.contentScaleFactor : 1.0;
  BOOL changed = !CGRectEqualToRect(self.frame, frame) ||
                 (framebufferWidth > 0 && (fabs(framebufferWidth - frame.size.width * scale) > 1 ||
                                           fabs(framebufferHeight - frame.size.height * scale) > 1));
  if (changed)
  {
    framebufferResizeRequested = TRUE;
    self.frame = frame;
    [self setNeedsLayout];
  }
''')

# --- no safe-area insets in the GUI: the skin draws its own margins. Stock code applied the window's safe area (and
# kept a stale value when it became zero), which on the iPhone Duo's outer screen shoved and shrank the whole UI
# (content started ~15% in from the left and was 14% narrower) and left stale insets after fold/unfold.
edit(ctl_m, """  // apply safe area to Kodi GUI
  UIEdgeInsets __block insets;""", """  // Portal: the skin draws its own margins, so Kodi gets no GUI insets on the built-in screen.
  guiInsets = EdgeInsets{};
  if (YES)
    return;
  // apply safe area to Kodi GUI
  UIEdgeInsets __block insets;""")

# --- controller: keep GL view == view bounds, tell Kodi when the size changes
edit(ctl_h, '- (void)setGUIInsetsFromMainThread:(BOOL)isMainThread;',
     '- (void)setGUIInsetsFromMainThread:(BOOL)isMainThread;\n- (void)syncGLViewToViewBounds;')
edit(ctl_m, '''-(void)viewDidLoad
{
  [super viewDidLoad];
}
''', '''-(void)viewDidLoad
{
  [super viewDidLoad];
  // Safety net for fold/unfold: the UIKit callbacks are not reliable on the Duo, so also compare the view with
  // Kodi's render size twice a second (cheap: both steps return at once when nothing changed).
  static NSTimer* s_sizeWatch;
  if (!s_sizeWatch)
  {
    s_sizeWatch = [NSTimer scheduledTimerWithTimeInterval:0.5 repeats:YES block:^(NSTimer* timer) {
      if (g_xbmcController)
        [g_xbmcController syncGLViewToViewBounds];
    }];
  }
}
//--------------------------------------------------------------
// UIScene: the window (and so this view) changes size with the scene (fold/unfold, split view...).
// The GL drawable and Kodi's display resolution always follow the view, never UIScreen modes.
- (void)syncGLViewToViewBounds
{
  if (!m_glView || !self.isViewLoaded)
    return;
  [m_glView resizeFrameBuffer];
  if (g_xbmcController == self && m_glView.isXBMCAlive)
  {
    auto winSystem = dynamic_cast<CWinSystemIOS*>(CServiceBroker::GetWinSystem());
    if (winSystem)
      winSystem->OnViewSizeChanged();
  }
}
//--------------------------------------------------------------
- (void)viewDidLayoutSubviews
{
  [super viewDidLayoutSubviews];
  [self syncGLViewToViewBounds];
}
//--------------------------------------------------------------
- (void)viewWillTransitionToSize:(CGSize)size
       withTransitionCoordinator:(id<UIViewControllerTransitionCoordinator>)coordinator
{
  [super viewWillTransitionToSize:size withTransitionCoordinator:coordinator];
  [coordinator animateAlongsideTransition:nil
                               completion:^(id<UIViewControllerTransitionCoordinatorContext> context) {
                                 [self syncGLViewToViewBounds];
                               }];
}
''')
edit(m, '''- (void)sceneDidBecomeActive:(UIScene*)scene''', '''- (void)windowScene:(UIWindowScene*)windowScene
    didUpdateCoordinateSpace:(id<UICoordinateSpace>)previousCoordinateSpace
        interfaceOrientation:(UIInterfaceOrientation)previousInterfaceOrientation
             traitCollection:(UITraitCollection*)previousTraitCollection
{
  [g_xbmcController syncGLViewToViewBounds];
}

- (void)sceneDidBecomeActive:(UIScene*)scene''')

# --- screen manager: never change the built-in display's UIScreenMode (it shrinks the app on the Duo)
edit(ios / 'IOSScreenManager.mm', '''    //set new screen mode
    [newScreen setCurrentMode:mode];

    //mode couldn't be applied to external screen
    //wonkey screen!
    if([newScreen currentMode] != mode)
    {
      NSLog(@"Error setting screen mode!");
      screenChangeEvent.Set();
      return;
    }
''', '''    // The built-in display keeps its own mode (UIScene sizing comes from the window); only external screens switch modes.
    if (newScreen != UIScreen.mainScreen)
    {
      //set new screen mode
      [newScreen setCurrentMode:mode];

      //mode couldn't be applied to external screen
      //wonkey screen!
      if([newScreen currentMode] != mode)
      {
        NSLog(@"Error setting screen mode!");
        screenChangeEvent.Set();
        return;
      }
    }
''')

# --- window system: Kodi's resolution for the built-in display is the view's pixel size
edit(win_h, '  void MoveToTouchscreen();', '  void MoveToTouchscreen();\n  void OnViewSizeChanged();')
edit(win_m, '''  int screenIdx = GetDisplayIndexFromSettings();

  //get the mode to pass to the controller
  UIScreenMode *newMode''', '''  int screenIdx = GetDisplayIndexFromSettings();

  // built-in display: the drawable already is the window size; no UIScreenMode switch (see SCENE_NOTES.md)
  if (screenIdx == 0 && ![[IOSScreenManager sharedInstance] isExternalScreen])
    return true;

  //get the mode to pass to the controller
  UIScreenMode *newMode''')
edit(win_m, '''  UIScreen *aScreen = [[UIScreen screens]objectAtIndex:screenIdx];
  //found external screen
''', '''  UIScreen *aScreen = [[UIScreen screens]objectAtIndex:screenIdx];
  if (screenIdx == 0)
  {
    // built-in display: one entry, the window's pixel size (the UIScreenModes can be smaller than the window)
    if (m_internalTouchscreenResolutionWidth > 0 && m_internalTouchscreenResolutionHeight > 0)
    {
      UpdateDesktopResolution(res, CONST_TOUCHSCREEN, m_internalTouchscreenResolutionWidth,
                              m_internalTouchscreenResolutionHeight, refreshrate, 0);
      CServiceBroker::GetWinSystem()->GetGfxContext().ResetOverscan(res);
      CDisplaySettings::GetInstance().AddResolutionInfo(res);
      return;
    }
  }
  //found external screen
''')
edit(win_m, '''void CWinSystemIOS::UpdateResolutions()''', '''// The window/view changed size (fold/unfold, rotation): make Kodi's desktop resolution the new pixel size.
void CWinSystemIOS::OnViewSizeChanged()
{
  if (!m_bWindowCreated || [[IOSScreenManager sharedInstance] isExternalScreen])
    return;
  CGSize size = [g_xbmcController getScreenSize];
  int w = static_cast<int>(size.width + 0.5);
  int h = static_cast<int>(size.height + 0.5);
  // Compare with what the GUI is really drawing at (GetWidth/GetHeight), not with the last size we stored: a stored
  // size can be current while the render viewport is still the old screen's (fold/unfold left the UI at 71% or 140%).
  if (w <= 0 || h <= 0 || (w == GetGfxContext().GetWidth() && h == GetGfxContext().GetHeight() &&
                           w == m_internalTouchscreenResolutionWidth && h == m_internalTouchscreenResolutionHeight))
    return;
  m_internalTouchscreenResolutionWidth = w;
  m_internalTouchscreenResolutionHeight = h;

  auto& gfx = GetGfxContext();
  RESOLUTION current = gfx.GetVideoResolution();
  UpdateDesktopResolution(CDisplaySettings::GetInstance().GetResolutionInfo(RES_DESKTOP), CONST_TOUCHSCREEN, w, h, 0.0, 0);
  if (current > RES_DESKTOP)
    UpdateDesktopResolution(CDisplaySettings::GetInstance().GetResolutionInfo(current), CONST_TOUCHSCREEN, w, h, 0.0, 0);
  [g_xbmcController setGUIInsetsFromMainThread:YES];
  // posted, never sent: this runs on the main thread and Kodi's thread may be waiting for it
  CServiceBroker::GetAppMessenger()->PostMsg(TMSG_SETVIDEORESOLUTION, current, 1);
}

void CWinSystemIOS::UpdateResolutions()''')

# ===================== keyboard path hardening =====================
edit(ctl_m, '  unichar currentKey = [text characterAtIndex:0];', '  if (text.length == 0)\n    return;\n  unichar currentKey = [text characterAtIndex:0];')
edit(ctl_m, '''- (CGRect)fullscreenSubviewFrame
{
  return UIEdgeInsetsInsetRect(self.view.bounds, m_window.safeAreaInsets);''', '''- (CGRect)fullscreenSubviewFrame
{
  if (!self.isViewLoaded)
    return CGRectZero;
  return UIEdgeInsetsInsetRect(self.view.bounds, self.view.safeAreaInsets);''')
edit(ctl_m, '''- (void) activateKeyboard:(UIView *)view
{
  [self.view addSubview:view];
  m_glView.userInteractionEnabled = NO;''', '''- (void) activateKeyboard:(UIView *)view
{
  if (!view || !self.isViewLoaded)
    return;
  view.frame = [self fullscreenSubviewFrame];
  view.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleHeight;
  [self.view addSubview:view];
  m_glView.userInteractionEnabled = NO;''')
edit(ctl_m, '''- (void) deactivateKeyboard:(UIView *)view
{
  [view removeFromSuperview];''', '''- (void) deactivateKeyboard:(UIView *)view
{
  [view removeFromSuperview];''')
edit(ios / 'IOSKeyboardView.mm', '''  auto keyboardFrame = [notification.userInfo[UIKeyboardFrameEndUserInfoKey] CGRectValue];
  // although converting isn't really necessary in our case, as the holder view occupies
  // the whole screen, technically it's more correct
  auto convertedFrame = [self convertRect:keyboardFrame
                      fromCoordinateSpace:UIScreen.mainScreen.coordinateSpace];''', '''  NSValue* frameValue = notification.userInfo[UIKeyboardFrameEndUserInfoKey];
  if (![frameValue isKindOfClass:NSValue.class])
    return;
  auto keyboardFrame = frameValue.CGRectValue;
  // UIScene: the keyboard frame is in the coordinate space of the screen of this view's scene,
  // UIScreen.mainScreen can be nil/another screen (convertRect with a nil space throws)
  UIScreen* screen = self.window.windowScene.screen ?: self.window.screen ?: UIScreen.mainScreen;
  if (!screen || !self.window)
    return;
  auto convertedFrame = [self convertRect:keyboardFrame fromCoordinateSpace:screen.coordinateSpace];''')


# ===================== Round 3: touch crash hardening + breadcrumbs =====================
# -[UIGestureRecognizer locationOfTouch:0 inView:] throws NSRangeException when numberOfTouches == 0; the tap handler
# (which fires for almost every touch, incl. Search) did not guard it.
edit(ctl_m, '''    CGPoint point = [sender locationOfTouch:0 inView:m_glView];
    point.x *= screenScale;
    point.y *= screenScale;
    //NSLog(@"%s singleTap", __PRETTY_FUNCTION__);''', '''    CGPoint point = sender.numberOfTouches > 0 ? [sender locationOfTouch:0 inView:m_glView]
                                               : [sender locationInView:m_glView];
    NSLog(@"[scene] tap at %.1f,%.1f (view %.0fx%.0f, scale %.2f, touches %lu)", point.x, point.y,
          m_glView.bounds.size.width, m_glView.bounds.size.height, screenScale,
          static_cast<unsigned long>(sender.numberOfTouches));
    point.x *= screenScale;
    point.y *= screenScale;
    //NSLog(@"%s singleTap", __PRETTY_FUNCTION__);''')
edit(ctl_m, '''    UITouch *touch = (UITouch *)[[touches allObjects] objectAtIndex:0];
    CGPoint point = [touch locationInView:m_glView];''', '''    UITouch *touch = (UITouch *)[[touches allObjects] firstObject];
    if (!touch)
      return;
    CGPoint point = [touch locationInView:m_glView];''')
# breadcrumbs around keyboard activation / resize
edit(ctl_m, '''  if (!view || !self.isViewLoaded)
    return;
  view.frame''', '''  NSLog(@"[scene] activateKeyboard view=%@ loaded=%d window=%@", view, self.isViewLoaded, self.view.window);
  if (!view || !self.isViewLoaded)
    return;
  view.frame''')
edit(ctl_m, '''  [m_glView resizeFrameBuffer];
  if (g_xbmcController == self''', '''  NSLog(@"[scene] sync view=%@ window=%@ gl=%@ scale=%.2f", NSStringFromCGRect(self.view.bounds),
        NSStringFromCGRect(self.view.window.bounds), NSStringFromCGRect(m_glView.frame), screenScale);
  [m_glView resizeFrameBuffer];
  if (g_xbmcController == self''')
# log uncaught exceptions with their stack (readable in the Analytics .ips / Console)
edit(ios / 'XBMCApplication.mm', '''    signal(SIGPIPE, SigPipeHandler);
''', '''    signal(SIGPIPE, SigPipeHandler);
    NSSetUncaughtExceptionHandler([](NSException* e) {
      NSLog(@"[scene] UNCAUGHT %@: %@\\n%@", e.name, e.reason, e.callStackSymbols);
    });
''')


# ===================== Round 4: crash log Kodi-2026-12-18-211339.ips =====================
# SIGSEGV at 0x0 in CDarwinEmbedKeyboard::ShowAndGetInput (thread 'keyboard'): std::string was built from a nil
# UTF8String (UITextField.text can be nil). Same pattern in textChanged: and the setKeyboardText: log line.
emb = root / 'xbmc/platform/darwin/ios-common'
edit(emb / 'DarwinEmbedKeyboardView.mm', '''  dispatch_sync(dispatch_get_main_queue(), ^{
    result = m_inputTextField.text;
  });
  return result;''', '''  dispatch_sync(dispatch_get_main_queue(), ^{
    result = m_inputTextField.text;
  });
  return result ?: @"";''')
edit(emb / 'DarwinEmbedKeyboardView.mm', '''  if (m_darwinEmbedKeyboard)
    m_darwinEmbedKeyboard->fireCallback(m_inputTextField.text.UTF8String);''', '''  if (m_darwinEmbedKeyboard)
  {
    const char* utf8 = m_inputTextField.text.UTF8String;
    m_darwinEmbedKeyboard->fireCallback(utf8 ? utf8 : "");
  }''')
edit(emb / 'DarwinEmbedKeyboardView.mm', '''  CLog::Log(LOGDEBUG, "{}: {}, {}", __PRETTY_FUNCTION__, aText.UTF8String, closeKeyboard);''',
     '''  CLog::Log(LOGDEBUG, "{}: {}, {}", __PRETTY_FUNCTION__, aText.UTF8String ? aText.UTF8String : "", closeKeyboard);''')


# ===================== Round 5: crash-proof keyboard by design + generic keyboard switch =====================
import os
# PORTAL_GENERIC_KEYBOARD=1 (default): never use the native UIKit keyboard (CDarwinEmbedKeyboard); every text input opens
# Kodi's own CGUIDialogKeyboardGeneric (skin DialogKeyboard.xml). Set to 0 to compare with the (hardened) native keyboard.
GENERIC_KEYBOARD = os.environ.get('PORTAL_GENERIC_KEYBOARD', '1') != '0'
print('generic keyboard:', GENERIC_KEYBOARD)
if GENERIC_KEYBOARD:
    edit(root / 'xbmc/guilib/GUIKeyboardFactory.cpp', '''  useKodiKeyboard = CDarwinEmbedKeyboard::hasExternalKeyboard();
#endif // defined(TARGET_DARWIN_TVOS)
#endif
''', '''  useKodiKeyboard = CDarwinEmbedKeyboard::hasExternalKeyboard();
#endif // defined(TARGET_DARWIN_TVOS)
  useKodiKeyboard = true; // PORTAL_GENERIC_KEYBOARD: no native UIKit keyboard, always Kodi's own dialog
#endif
''')

# --- native keyboard: one function, no lock held across main-queue waits, view released on the main thread,
# every failure cancels gracefully (returns false, typedString = the current text) instead of dereferencing.
edit(emb / 'DarwinEmbedKeyboard.mm', '''  // we are in xbmc main thread or python module thread.
  @autoreleasepool
  {
    @synchronized([KeyboardView class])
    {
      // in case twice open keyboard.
      if (m_impl->g_pKeyboard)
        return false;

      //create the keyboardview
      KEYBOARDVIEW_CLASS* __block keyboardView;
      dispatch_sync(dispatch_get_main_queue(), ^{
        // assume we are only drawn on the mainscreen ever!
        auto keyboardFrame = [g_xbmcController fullscreenSubviewFrame];
        keyboardView = [[KEYBOARDVIEW_CLASS alloc] initWithFrame:keyboardFrame];
      });
      ////////////////////////////////////////////
      if (!keyboardView)
        return false;
      m_impl->g_pKeyboard = keyboardView;

      // inform the controller that the native keyboard is active
      // basically as long as m_impl->g_pKeyboard exists...
      [g_xbmcController nativeKeyboardActive:true];
    }

    m_pCharCallback = pCallback;

    // init keyboard stuff
    SetTextToKeyboard(initialString);
    [m_impl->g_pKeyboard setHidden:bHiddenInput];
    [m_impl->g_pKeyboard setHeading:@(heading.c_str())];
    m_impl->g_pKeyboard.darwinEmbedKeyboard = this; // for calling back
    bool confirmed = false;
    if (!m_canceled)
    {
      [m_impl->g_pKeyboard setCancelFlag:&m_canceled];
      // workaround for multiple keyboardviews running quickly - race condition
      sleep(1);

      [m_impl->g_pKeyboard activate]; // blocks and shows keyboard
      // user is done - get resulted text and confirmation
      confirmed = [m_impl->g_pKeyboard isConfirmed];
      if (confirmed)
        typedString = m_impl->g_pKeyboard.text.UTF8String;
    }
    @synchronized([KeyboardView class])
    {
      m_impl->g_pKeyboard = nil;
      [g_xbmcController nativeKeyboardActive:false];
    }
    return confirmed;
  }
}
''', '''  // We are on Kodi's 'keyboard' thread (or a python thread), never the UI thread. UIKit is only touched inside
  // main-queue blocks. Any problem with the native view cancels gracefully with the current text.
  NSLog(@"[scene] ShowAndGetInput enter main=%d controller=%@", [NSThread isMainThread], g_xbmcController);
  if (!g_xbmcController || [NSThread isMainThread]) // dispatch_sync to main from main would deadlock
  {
    typedString = initialString;
    return false;
  }
  @autoreleasepool
  {
    // Create the view on the main thread, outside of any lock (main must never wait for a lock we hold).
    KEYBOARDVIEW_CLASS* __block keyboardView = nil;
    dispatch_sync(dispatch_get_main_queue(), ^{
      @try
      {
        if (g_xbmcController.isViewLoaded && g_xbmcController.view.window)
          keyboardView = [[KEYBOARDVIEW_CLASS alloc] initWithFrame:[g_xbmcController fullscreenSubviewFrame]];
        else
          NSLog(@"[scene] keyboard: controller view is not in a window");
      }
      @catch (NSException* e)
      {
        NSLog(@"[scene] keyboard view creation threw %@: %@", e.name, e.reason);
        keyboardView = nil;
      }
    });
    if (!keyboardView)
    {
      typedString = initialString;
      return false;
    }
    NSLog(@"[scene] keyboard view created %@ frame %@", keyboardView, NSStringFromCGRect(keyboardView.frame));

    bool opened = false;
    @synchronized([KeyboardView class])
    {
      // in case twice open keyboard.
      if (!m_impl->g_pKeyboard)
      {
        m_impl->g_pKeyboard = keyboardView;
        opened = true;
      }
    }
    if (!opened)
    {
      dispatch_sync(dispatch_get_main_queue(), ^{ keyboardView = nil; }); // UIView must die on main
      typedString = initialString;
      return false;
    }

    // inform the controller that the native keyboard is active
    [g_xbmcController nativeKeyboardActive:true];
    m_pCharCallback = pCallback;

    // init keyboard stuff
    SetTextToKeyboard(initialString);
    [keyboardView setHidden:bHiddenInput];
    [keyboardView setHeading:@(heading.c_str())];
    keyboardView.darwinEmbedKeyboard = this; // for calling back
    bool confirmed = false;
    if (!m_canceled)
    {
      [keyboardView setCancelFlag:&m_canceled];
      // workaround for multiple keyboardviews running quickly - race condition
      sleep(1);

      [keyboardView activate]; // blocks and shows keyboard
      // user is done - get resulted text and confirmation
      confirmed = [keyboardView isConfirmed];
      if (confirmed)
      {
        // UITextField.text (and so UTF8String) can be nil; std::string(nullptr) crashes
        const char* utf8 = keyboardView.text.UTF8String;
        typedString = utf8 ? utf8 : "";
      }
    }
    keyboardView.darwinEmbedKeyboard = nullptr; // this object goes away after we return
    @synchronized([KeyboardView class])
    {
      m_impl->g_pKeyboard = nil;
    }
    [g_xbmcController nativeKeyboardActive:false];
    dispatch_sync(dispatch_get_main_queue(), ^{ keyboardView = nil; }); // last reference is dropped on main
    NSLog(@"[scene] ShowAndGetInput done confirmed=%d", confirmed);
    return confirmed;
  }
}
''')
edit(emb / 'DarwinEmbedKeyboard.mm', '''  if (!m_impl->g_pKeyboard)
    return false;
  [m_impl->g_pKeyboard setKeyboardText:@(text.c_str()) closeKeyboard:closeKeyboard ? YES : NO];
  return true;''', '''  // take a strong reference under the lock: the keyboard thread resets g_pKeyboard concurrently
  KEYBOARDVIEW_CLASS* keyboard = nil;
  @synchronized([KeyboardView class])
  {
    keyboard = m_impl->g_pKeyboard;
  }
  if (!keyboard)
    return false;
  [keyboard setKeyboardText:@(text.c_str()) closeKeyboard:closeKeyboard ? YES : NO];
  return true;''')

# --- keyboard view: main-thread safe waits, no endless wait if the view never attached, @try around UIKit work
edit(emb / 'DarwinEmbedKeyboardView.mm', '''static CEvent keyboardFinishedEvent;
''', '''static CEvent keyboardFinishedEvent;

// UIKit work runs on the main queue; dispatch_sync from the main thread itself (e.g. a text callback that sets
// text again) would deadlock, so run inline there.
static void KBRunOnMain(dispatch_block_t block)
{
  if ([NSThread isMainThread])
    block();
  else
    dispatch_sync(dispatch_get_main_queue(), block);
}
''')
edit(emb / 'DarwinEmbedKeyboardView.mm', '''  dispatch_sync(dispatch_get_main_queue(), ^{
    [g_xbmcController activateKeyboard:self];
    [self layoutIfNeeded];
    [m_inputTextField becomeFirstResponder];
    keyboardFinishedEvent.Reset();
  });

  // we are waiting on the user finishing the keyboard
  while (!keyboardFinishedEvent.Wait(500ms))
  {
  }''', '''  KBRunOnMain(^{
    keyboardFinishedEvent.Reset();
    @try
    {
      [g_xbmcController activateKeyboard:self];
      [self layoutIfNeeded];
      BOOL became = [m_inputTextField becomeFirstResponder];
      NSLog(@"[scene] keyboard becomeFirstResponder=%d window=%@ superview=%@", became, m_inputTextField.window,
            self.superview);
      // not attached to a window: no keyboard will ever appear and nobody would end the wait below
      if (!self.superview || !self.window)
        [self deactivate];
    }
    @catch (NSException* e)
    {
      NSLog(@"[scene] keyboard activate threw %@: %@", e.name, e.reason);
      [self deactivate];
    }
  });

  // we are waiting on the user finishing the keyboard (or Kodi cancelling it)
  bool cancelSent = false;
  while (!keyboardFinishedEvent.Wait(500ms))
  {
    if (!cancelSent && m_canceled && *m_canceled)
    {
      cancelSent = true;
      NSLog(@"[scene] keyboard cancelled by Kodi");
      dispatch_async(dispatch_get_main_queue(), ^{
        [self deactivate];
      });
    }
  }''')
edit(emb / 'DarwinEmbedKeyboardView.mm', '''    // always called in the mainloop context
    // detach the keyboard view from our main controller
    [g_xbmcController deactivateKeyboard:self];

    // no more notification we want to receive.
    [[NSNotificationCenter defaultCenter] removeObserver:self];

    keyboardFinishedEvent.Set();''', '''    // always called in the mainloop context
    @try
    {
      // detach the keyboard view from our main controller
      [g_xbmcController deactivateKeyboard:self];

      // no more notification we want to receive.
      [[NSNotificationCenter defaultCenter] removeObserver:self];
    }
    @catch (NSException* e)
    {
      NSLog(@"[scene] keyboard deactivate threw %@: %@", e.name, e.reason);
    }
    // always release the waiting keyboard thread
    keyboardFinishedEvent.Set();''')
edit(emb / 'DarwinEmbedKeyboardView.mm', '  dispatch_sync(dispatch_get_main_queue(), ^{\n', '  KBRunOnMain(^{\n', count=4)  # text, setKeyboardText, setHeading, setHidden

# nil userInfo.description -> nullptr into fmt would crash
edit(ios / 'IOSKeyboardView.mm', 'notification.userInfo.description.UTF8String', '(notification.userInfo.description ?: @"").UTF8String', count=2)

# --- controller: take the screen from the window's scene (UIScreen.mainScreen is deprecated in scenes)
edit(ctl_m, '''  m_glView = [[IOSEAGLView alloc] initWithFrame:self.view.bounds withScreen:UIScreen.mainScreen];''',
     '''  UIScreen* sceneScreen = m_window.windowScene.screen ?: UIScreen.mainScreen;
  NSLog(@"[scene] loadView bounds %@ scene %@ screen scale %.2f", NSStringFromCGRect(self.view.bounds), m_window.windowScene, sceneScreen.scale);
  m_glView = [[IOSEAGLView alloc] initWithFrame:self.view.bounds withScreen:sceneScreen];''')
edit(ctl_m, '  screenScale = [m_glView getScreenScale:[UIScreen mainScreen]];', '  screenScale = [m_glView getScreenScale:sceneScreen];')
# only tell Kodi about size changes once the view is in a window (size callbacks can arrive before that)
edit(ctl_m, '''m_glView.isXBMCAlive)
  {
    auto winSystem''', '''m_glView.isXBMCAlive && self.view.window)
  {
    auto winSystem''')

# --- OnViewSizeChanged: never before the window system / render system / messenger are ready
edit(win_m, '''  if (!m_bWindowCreated || [[IOSScreenManager sharedInstance] isExternalScreen])
    return;
  CGSize size''', '''  if (!m_bWindowCreated || !g_xbmcController || !CServiceBroker::GetAppMessenger() ||
      [[IOSScreenManager sharedInstance] isExternalScreen])
  {
    NSLog(@"[scene] OnViewSizeChanged ignored: window system not ready");
    return;
  }
  CGSize size''')
edit(win_m, '''  RESOLUTION current = gfx.GetVideoResolution();
''', '''  RESOLUTION current = gfx.GetVideoResolution();
  NSLog(@"[scene] OnViewSizeChanged %dx%d current=%d", w, h, static_cast<int>(current));
''')
edit(win_m, '  if (current > RES_DESKTOP)\n    UpdateDesktopResolution', '  if (current > RES_DESKTOP && static_cast<size_t>(current) < CDisplaySettings::GetInstance().ResolutionInfoSize())\n    UpdateDesktopResolution')
# UIScreen.screens index from settings may be stale (external screen gone)
edit(win_m, '  UIScreen *aScreen = [[UIScreen screens]objectAtIndex:screenIdx];\n  if (screenIdx == 0)',
     '  if (screenIdx < 0 || screenIdx >= static_cast<int>(UIScreen.screens.count))\n  {\n    NSLog(@"[scene] FillInVideoModes: screen index %d out of range, using 0", screenIdx);\n    screenIdx = 0;\n  }\n  UIScreen *aScreen = [[UIScreen screens]objectAtIndex:screenIdx];\n  if (screenIdx == 0)')
edit(win_m, '  UIScreen *screen = [[UIScreen screens] objectAtIndex:screenIdx];',
     '  if (screenIdx < 0 || screenIdx >= static_cast<int>(UIScreen.screens.count))\n    screenIdx = 0;\n  UIScreen *screen = [[UIScreen screens] objectAtIndex:screenIdx];')

# --- scene delegate: breadcrumbs, @try around controller creation, disconnect / reconnect
edit(m, '''  if (![scene isKindOfClass:UIWindowScene.class] || g_xbmcController)
    return;

  UIWindowScene* windowScene = static_cast<UIWindowScene*>(scene);
  XBMCController* controller = [[XBMCController alloc] initWithFrame:windowScene.coordinateSpace.bounds
                                                          withScreen:windowScene.screen
                                                         windowScene:windowScene];
  self.window = controller.view.window;
  [controller startAnimation];''', '''  NSLog(@"[scene] willConnect scene=%@ existing controller=%@", scene, g_xbmcController);
  if (![scene isKindOfClass:UIWindowScene.class] || g_xbmcController)
    return;

  UIWindowScene* windowScene = static_cast<UIWindowScene*>(scene);
  @try
  {
    XBMCController* controller = [[XBMCController alloc] initWithFrame:windowScene.coordinateSpace.bounds
                                                            withScreen:windowScene.screen
                                                           windowScene:windowScene];
    self.window = controller.view.window;
    NSLog(@"[scene] controller created, window=%@", self.window);
    [controller startAnimation];
  }
  @catch (NSException* e)
  {
    NSLog(@"[scene] controller creation threw %@: %@\\n%@", e.name, e.reason, e.callStackSymbols);
  }''')
edit(m, '- (void)sceneWillEnterForeground:(UIScene*)scene', '''- (void)sceneDidDisconnect:(UIScene*)scene
{
  // single-scene app: the controller (and Kodi's thread) outlive the scene's window, so only log it
  NSLog(@"[scene] didDisconnect %@", scene);
  self.window = nil;
}

- (void)sceneWillEnterForeground:(UIScene*)scene''')


# --- Portal: cap menu/browse redraws at ~30 fps to run cooler; playback keeps the uncapped loop (video pacing unchanged)
edit(root / 'xbmc/application/Application.cpp', '''      Render();
    }
    else if (!renderGUI)''', '''      Render();
      if (!GetComponent<CApplicationPlayer>()->IsPlayingVideo())
      {
        const auto spent = std::chrono::duration_cast<std::chrono::milliseconds>(
            std::chrono::steady_clock::now() - lastFrameTime).count();
        if (spent < 33)
          KODI::TIME::Sleep(std::chrono::milliseconds(33 - spent));
      }
    }
    else if (!renderGUI)''')

# --- fold/unfold: a scene window must resize its root/transition view with the scene. Kodi's "turn off autoresizing"
# (XBMCController.mm:582) leaves the root view and GL view at the first screen's size. No frame assignments here.
edit(ctl_m, '''  /* Turn off autoresizing */
  m_window.autoresizingMask = 0;
  m_window.autoresizesSubviews = NO;
''', '''  /* Turn off autoresizing (classic UIScreen windows only; a scene window follows its scene) */
  if (!m_window.windowScene)
  {
    m_window.autoresizingMask = 0;
    m_window.autoresizesSubviews = NO;
  }
''')

# --- DIAG: log the geometry chain to Kodi's log ([fold] prefix) whenever it changes
edit(ctl_h, '- (void)syncGLViewToViewBounds;', '- (void)syncGLViewToViewBounds;\n- (void)logGeometry:(NSString*)tag;')
edit(ctl_m, '''- (void)syncGLViewToViewBounds
{
  if (!m_glView || !self.isViewLoaded)
    return;
''', '''- (void)logGeometry:(NSString*)tag
{
  @try
  {
    UIWindowScene* ws = m_window.windowScene;
    UIScreen* sc = ws.screen ?: UIScreen.mainScreen;
    NSMutableString* chain = [NSMutableString string];
    for (UIView* v = m_glView; v; v = v.superview)
      [chain appendFormat:@"%@%@ ", NSStringFromClass(v.class), NSStringFromCGRect(v.frame)];
    NSString* s = [NSString stringWithFormat:
        @"window f=%@ autoresizeSubviews=%d | sceneSpace=%@ | scene.screen b=%@ | main b=%@ | viewB=%@ | glB=%@ | chain=%@",
        NSStringFromCGRect(m_window.frame), m_window.autoresizesSubviews,
        NSStringFromCGRect(ws.coordinateSpace.bounds), NSStringFromCGRect(sc.bounds),
        NSStringFromCGRect(UIScreen.mainScreen.bounds), NSStringFromCGRect(self.view.bounds),
        NSStringFromCGRect(m_glView.bounds), chain];
    static NSString* last;
    if ([s isEqualToString:last])
      return;
    last = s;
    CLog::Log(LOGINFO, "[fold] {}: {}", tag.UTF8String, s.UTF8String);
  }
  @catch (NSException* e)
  {
  }
}
//--------------------------------------------------------------
- (void)syncGLViewToViewBounds
{
  if (!m_glView || !self.isViewLoaded)
    return;
  [self logGeometry:@"sync"];
''')

# --- Portal: thermal/low-power aware menu cap (never during video) + slower background loop
winsys = root / 'xbmc/windowing/ios/WinSystemIOS.mm'
app = root / 'xbmc/application/Application.cpp'
winsys = root / 'xbmc/windowing/ios/WinSystemIOS.mm'

# --- (1) thermal state -> menu cap, computed in ObjC, cached in an atomic (the loop never calls into ObjC).
# Nominal/Fair = 33 ms (30 fps, same as today), Serious = 50 ms (20 fps), Critical = 66 ms (15 fps),
# Low Power Mode = at least 50 ms. Applies only to the non-video branch added by apply_scene_patch.py.
edit(winsys, '\nvoid CWinSystemIOS::PresentRenderImpl(bool rendered)', r'''
// Portal: GUI frame-interval cap (ms) for menus/browse, driven by thermal state / Low Power Mode.
#include <atomic>
static std::atomic<int> s_portalMenuCapMs{33};

static void PortalUpdateMenuCap()
{
  NSProcessInfo* pi = NSProcessInfo.processInfo;
  int ms = 33;
  switch (pi.thermalState)
  {
    case NSProcessInfoThermalStateSerious:
      ms = 50;
      break;
    case NSProcessInfoThermalStateCritical:
      ms = 66;
      break;
    default:
      break;
  }
  if (pi.lowPowerModeEnabled && ms < 50)
    ms = 50;
  s_portalMenuCapMs.store(ms);
}

int PortalMenuFrameCapMs()
{
  static dispatch_once_t once;
  dispatch_once(&once, ^{
    PortalUpdateMenuCap();
    NSNotificationCenter* nc = NSNotificationCenter.defaultCenter;
    [nc addObserverForName:NSProcessInfoThermalStateDidChangeNotification object:nil queue:nil
                usingBlock:^(NSNotification*) { PortalUpdateMenuCap(); }];
    [nc addObserverForName:NSProcessInfoPowerStateDidChangeNotification object:nil queue:nil
                usingBlock:^(NSNotification*) { PortalUpdateMenuCap(); }];
  });
  return s_portalMenuCapMs.load();
}

void CWinSystemIOS::PresentRenderImpl(bool rendered)''')

# declare it for the shared Application.cpp (only compiled-in on iOS/tvOS)
edit(app, '\nvoid CApplication::Render()\n{', '''
#ifdef TARGET_DARWIN_EMBEDDED
int PortalMenuFrameCapMs(); // WinSystemIOS.mm
#endif

void CApplication::Render()
{''')

# Replace the fixed 33 ms menu cap (added by apply_scene_patch.py) with the thermal-aware one,

edit(app, '''      if (!GetComponent<CApplicationPlayer>()->IsPlayingVideo())
      {
        const auto spent = std::chrono::duration_cast<std::chrono::milliseconds>(
            std::chrono::steady_clock::now() - lastFrameTime).count();
        if (spent < 33)
          KODI::TIME::Sleep(std::chrono::milliseconds(33 - spent));
      }''', '''      {
        const auto player = GetComponent<CApplicationPlayer>();
        long long capMs = 0; // 0 = no cap: never set while video plays or is paused
        if (!player->IsPlayingVideo())
        {
#ifdef TARGET_DARWIN_EMBEDDED
          capMs = PortalMenuFrameCapMs();
#else
          capMs = 33;
#endif
        }
        if (capMs > 0)
        {
          const auto spent = std::chrono::duration_cast<std::chrono::milliseconds>(
              std::chrono::steady_clock::now() - lastFrameTime).count();
          if (spent < capMs)
            KODI::TIME::Sleep(std::chrono::milliseconds(capMs - spent));
        }
      }''')

# --- (2) backgrounded/inactive: GUI render already stops (SetRenderGUI(false) via pauseAnimation), but the loop
# still spins Process()+FrameMove at ~66 Hz. Slow it to 20 Hz when no video is playing (video is paused on
# inactive by becomeInactive, so IsPlayingVideo is true there -> keeps 15 ms, unchanged).
edit(app, '''      if (frameTime.count() < noRenderFrameTime)
        KODI::TIME::Sleep(std::chrono::milliseconds(noRenderFrameTime - frameTime.count()));''',
     '''      const unsigned int idleMs =
          GetComponent<CApplicationPlayer>()->IsPlayingVideo() ? noRenderFrameTime : 50;
      if (frameTime.count() < idleMs)
        KODI::TIME::Sleep(std::chrono::milliseconds(idleMs - frameTime.count()));''')

# (4) NSTimer in viewDidLoad: intentionally NOT changed (2 Hz, compare-only; negligible). Revisit after fold fix.
# (5) VideoSyncIos: no busy-wait (CEventGroup wait); display link only exists if videoplayer.usedisplayasclock
#     (default false). RenderSystemGLES::PresentRender already sleeps 40 ms when nothing was drawn. No change.

# --- fold diag v2: native writes Documents/portal_fold.log itself (kodi.log is rotated at launch and the Python
# copy never saw a line). Scene lifecycle + geometry with the process id, so relaunch vs resize is unambiguous.
edit(ctl_m, '\n@implementation XBMCController', r'''
#include <unistd.h>

void PortalFoldLog(NSString* text)
{
  @autoreleasepool
  {
    @try
    {
      static NSString* path;
      static NSDateFormatter* fmt;
      static dispatch_once_t once;
      dispatch_once(&once, ^{
        NSString* dir = NSSearchPathForDirectoriesInDomains(NSDocumentDirectory, NSUserDomainMask, YES).firstObject;
        path = [dir stringByAppendingPathComponent:@"portal_fold.log"];
        fmt = [[NSDateFormatter alloc] init];
        fmt.dateFormat = @"HH:mm:ss.SSS";
      });
      if (!path)
        return;
      NSFileManager* fm = NSFileManager.defaultManager;
      if ([[fm attributesOfItemAtPath:path error:nil] fileSize] > 300000)
        [fm removeItemAtPath:path error:nil];
      NSString* line = [NSString stringWithFormat:@"%@ pid=%d %@\n", [fmt stringFromDate:NSDate.date], getpid(), text];
      NSFileHandle* h = [NSFileHandle fileHandleForWritingAtPath:path];
      if (!h)
      {
        [line writeToFile:path atomically:NO encoding:NSUTF8StringEncoding error:nil];
        return;
      }
      [h seekToEndOfFile];
      [h writeData:[line dataUsingEncoding:NSUTF8StringEncoding]];
      [h closeFile];
    }
    @catch (NSException* e)
    {
    }
  }
}

@implementation XBMCController''')
edit(ctl_m, '    CLog::Log(LOGINFO, "[fold] {}: {}", tag.UTF8String, s.UTF8String);',
     '    CLog::Log(LOGINFO, "[fold] {}: {}", tag.UTF8String, s.UTF8String);\n    PortalFoldLog([NSString stringWithFormat:@"%@: %@", tag, s]);')
edit(ctl_h, '- (void)logGeometry:(NSString*)tag;', '- (void)logGeometry:(NSString*)tag;\n- (void)portalWatch;')
# the 0.5 s timer: log geometry and, only when the root view differs from its window, resize the VIEW (never the window)
edit(ctl_m, '''- (void)logGeometry:(NSString*)tag
{''', '''- (void)portalWatch
{
  @try
  {
    [self logGeometry:@"timer"];
    if (m_window && self.isViewLoaded && !m_window.hidden)
    {
      CGSize ws = m_window.bounds.size;
      CGSize vs = self.view.bounds.size;
      if (ws.width > 0 && ws.height > 0 && (fabs(ws.width - vs.width) > 1 || fabs(ws.height - vs.height) > 1))
      {
        PortalFoldLog([NSString stringWithFormat:@"fix: view %@ -> window %@", NSStringFromCGSize(vs), NSStringFromCGSize(ws)]);
        self.view.frame = CGRectMake(0, 0, ws.width, ws.height);
      }
    }
  }
  @catch (NSException* e)
  {
    PortalFoldLog([NSString stringWithFormat:@"portalWatch threw %@", e.reason]);
  }
}
//--------------------------------------------------------------
- (void)logGeometry:(NSString*)tag
{''')
edit(ctl_m, '''      if (g_xbmcController)
        [g_xbmcController syncGLViewToViewBounds];''', '''      if (g_xbmcController)
      {
        [g_xbmcController portalWatch];
        [g_xbmcController syncGLViewToViewBounds];
      }''')
# scene delegate lifecycle
edit(m, '@implementation XBMCSceneDelegate', 'void PortalFoldLog(NSString* text);\n\n@implementation XBMCSceneDelegate')
edit(m, '  NSLog(@"[scene] willConnect scene=%@ existing controller=%@", scene, g_xbmcController);',
     '  NSLog(@"[scene] willConnect scene=%@ existing controller=%@", scene, g_xbmcController);\n'
     '  PortalFoldLog([NSString stringWithFormat:@"willConnect scene=%@ existing=%d", scene, g_xbmcController != nil]);')
edit(m, '  NSLog(@"[scene] didDisconnect %@", scene);', '  NSLog(@"[scene] didDisconnect %@", scene);\n  PortalFoldLog([NSString stringWithFormat:@"didDisconnect %@", scene]);')
for _n in ('sceneDidBecomeActive', 'sceneWillResignActive', 'sceneDidEnterBackground', 'sceneWillEnterForeground'):
    edit(m, '- (void)%s:(UIScene*)scene\n{\n' % _n,
         '- (void)%s:(UIScene*)scene\n{\n  PortalFoldLog(@"%s");\n  [g_xbmcController logGeometry:@"%s"];\n' % (_n, _n, _n))
edit(m, '''             traitCollection:(UITraitCollection*)previousTraitCollection
{
  [g_xbmcController syncGLViewToViewBounds];''', '''             traitCollection:(UITraitCollection*)previousTraitCollection
{
  PortalFoldLog(@"didUpdateCoordinateSpace");
  [g_xbmcController logGeometry:@"didUpdateCoordinateSpace"];
  [g_xbmcController syncGLViewToViewBounds];''')
