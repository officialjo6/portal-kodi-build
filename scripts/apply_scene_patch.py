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
  if (w <= 0 || h <= 0 || (w == m_internalTouchscreenResolutionWidth && h == m_internalTouchscreenResolutionHeight))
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
edit(root / 'xbmc/platform/darwin/ios-common/DarwinEmbedKeyboard.mm', '''  // we are in xbmc main thread or python module thread.
  @autoreleasepool
  {''', '''  // we are in xbmc main thread or python module thread.
  if (!g_xbmcController)
    return false;
  @autoreleasepool
  {''')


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
edit(emb / 'DarwinEmbedKeyboard.mm', '''      if (!keyboardView)
        return false;
      m_impl->g_pKeyboard = keyboardView;''', '''      if (!keyboardView)
        return false;
      m_impl->g_pKeyboard = keyboardView;
      NSLog(@"[scene] keyboard view created %@ frame %@", keyboardView, NSStringFromCGRect(keyboardView.frame));''')
edit(emb / 'DarwinEmbedKeyboard.mm', '''    [m_impl->g_pKeyboard setHidden:bHiddenInput];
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
    }''', '''    // keep our own strong reference: m_impl->g_pKeyboard can be reset by another thread
    KEYBOARDVIEW_CLASS* keyboard = m_impl->g_pKeyboard;
    [keyboard setHidden:bHiddenInput];
    [keyboard setHeading:@(heading.c_str())];
    keyboard.darwinEmbedKeyboard = this; // for calling back
    bool confirmed = false;
    if (!m_canceled)
    {
      [keyboard setCancelFlag:&m_canceled];
      // workaround for multiple keyboardviews running quickly - race condition
      sleep(1);

      [keyboard activate]; // blocks and shows keyboard
      // user is done - get resulted text and confirmation
      confirmed = [keyboard isConfirmed];
      if (confirmed)
      {
        // UITextField.text (and so UTF8String) can be nil; std::string(nullptr) crashes
        NSString* text = keyboard.text;
        const char* utf8 = text.UTF8String;
        typedString = utf8 ? utf8 : "";
      }
    }''')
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
# keyboard really shows? breadcrumb after activation attempt (text field must be in a window to become first responder)
edit(emb / 'DarwinEmbedKeyboardView.mm', '''    [m_inputTextField becomeFirstResponder];
    keyboardFinishedEvent.Reset();''', '''    BOOL became = [m_inputTextField becomeFirstResponder];
    NSLog(@"[scene] keyboard becomeFirstResponder=%d window=%@ superview=%@", became, m_inputTextField.window, self.superview);
    keyboardFinishedEvent.Reset();''')
