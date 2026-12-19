# Kodi 21.3 iOS UIScene patch: notes (all edits are in scripts/apply_scene_patch.py)

## Bug 1: UI shrinks to the top-left ~71% after a few seconds (iPhone Duo, iOS 27.3)
Device report: window 951x669 pt, but controller view / GL view 678x466 pt and Kodi desktop mode 2034x1398 px (678x466 @3x).
Causes in the stock source:
- `IOSScreenManager.mm:79` `setScreen:withMode:` calls `[UIScreen setCurrentMode:]` on the built-in screen with a mode picked from
  `UIScreen.availableModes` (`WinSystemIOS.mm:198 getModeForResolution`, `:296 FillInVideoModes`). On the Duo the available mode
  (2034x1398) is smaller than the window; applying it shrinks the app's content area.
- `IOSEAGLView.mm:61 resizeFrameBuffer` sized the GL view from `currentScreen.bounds` and compared pixel sizes with point sizes.
- Kodi's resolution list for screen 0 came from UIScreenModes, so the GUI viewport (`ResetRenderSystem(res.w,res.h)`) was smaller than the drawable.
- Nothing reacted to scene size changes (fold/unfold).
Changes:
- `IOSScreenManager.setScreen:withMode:` no longer changes the mode of `UIScreen.mainScreen` (external screens unchanged).
- `CWinSystemIOS::SwitchToVideoMode` returns early for the built-in display; `FillInVideoModes(0)` lists one entry = the view's pixel size.
- `IOSEAGLView.resizeFrameBuffer` sizes the GL view to `superview.bounds` (the window-sized controller view) and compares pixels with pixels.
- `XBMCController.syncGLViewToViewBounds` runs from `viewDidLayoutSubviews`, `viewWillTransitionToSize:` and
  `-[XBMCSceneDelegate windowScene:didUpdateCoordinateSpace:...]`; it resizes the GL view and calls the new
  `CWinSystemIOS::OnViewSizeChanged()`, which updates RES_DESKTOP (and the current entry) to the new pixel size, re-applies GUI insets and
  PostMsg(TMSG_SETVIDEORESOLUTION) (posted, not sent: the main thread must never wait on Kodi's thread).
- The window is no longer given an explicit frame at scene connect; `initWithWindowScene:` windows follow their scene.

## Bug 2: crash when the on-screen keyboard opens (Search)
Cause not confirmed (no crash log). Audited every keyboard-path use of screen/window APIs and hardened:
- `IOSKeyboardView.mm:105 keyboardDidChangeFrame`: converted with `UIScreen.mainScreen.coordinateSpace` (a nil space throws). Now uses the view's
  window scene screen, with nil checks on the notification payload and the window.
- `XBMCController.mm:706 fullscreenSubviewFrame` used `m_window.safeAreaInsets`; now `self.view.safeAreaInsets`, and returns CGRectZero if the view is not loaded.
- `activateKeyboard:` now nil-checks, sizes the keyboard view to the controller view and gives it flexible autoresizing.
- `insertText:` crashed on an empty string (`characterAtIndex:0`); now ignored.
- `DarwinEmbedKeyboard.mm ShowAndGetInput` returns false if `g_xbmcController` is nil.
If it still crashes, get the log: Settings > Privacy & Security > Analytics & Improvements > Analytics Data > Kodi-*.ips (top frames).

## Round 3 (touch crashes, device evidence: crash on almost any touch after the shrink)
- `XBMCController.mm handleTap:` called `-[UIGestureRecognizer locationOfTouch:0 inView:]` without checking `numberOfTouches`;
  it throws NSRangeException when the recognizer reports 0 touches (every other handler checks). Now falls back to `locationInView:`.
- `touchesBegan:` used `objectAtIndex:0` on the touch set; now `firstObject` with a nil check.
- Numbers behind the 71%: UIScreen.scale = 3.0 but nativeScale ~2.14 (2034 px / 951 pt). 2034/2853 = 0.713. Anything that sizes the GUI
  from the mode (2034x1398) while the drawable is bounds*3 (2853x2007) draws into the top-left 71%. Kodi's resolution for the
  built-in display is now always bounds*screenScale, the same factor as the GL view's contentScaleFactor.
- Breadcrumbs (NSLog, prefix `[scene]`): tap points with view size/scale/touch count, `activateKeyboard`, every view/GL resync, and an
  uncaught-exception handler that logs name, reason and call stack.

## Round 4: the real crash (Kodi-2026-12-18-211339.ips)
SIGSEGV, KERN_INVALID_ADDRESS 0x0, thread `keyboard`, top frame `CDarwinEmbedKeyboard::ShowAndGetInput` (+536), called from
`CGUIDialogKeyboardTouch::Process`. Cause: `typedString = m_impl->g_pKeyboard.text.UTF8String;` builds a std::string from a nil
`UTF8String` (UITextField.text was nil). Same pattern in `-[KeyboardView textChanged:]` (fireCallback) and a CLog argument in `setKeyboardText:`.
Changes (DarwinEmbedKeyboard.mm / DarwinEmbedKeyboardView.mm): a nil-safe NSString to std::string conversion; the view is held in a local
strong variable after the lock is released instead of re-reading `m_impl->g_pKeyboard`; `-text` never returns nil; breadcrumb logs for
view creation and for `becomeFirstResponder` (result, text field window, superview) to show whether the field was really attached.

## Round 5: keyboard crash-proofing and the generic-keyboard switch
- `PORTAL_GENERIC_KEYBOARD` (workflow input `generic_keyboard`, default 1): `CGUIKeyboardFactory::ShowAndGetInput` always uses
  `CGUIDialogKeyboardGeneric` (skin `DialogKeyboard.xml`); the native UIKit keyboard is never created. `0` keeps the hardened native path.
- Native path (when enabled): view created and released on the main queue, no lock held across main-queue waits, `SetTextToKeyboard` copies
  the view under the lock, `dispatch_sync` to main is skipped when already on main, `@try/@catch` inside every main-queue block, no endless
  wait if the view never attached or Kodi cancels, failures return false with the current text.
- Scene: `[scene]` breadcrumbs for willConnect/disconnect, loadView uses the window scene's screen, size callbacks ignored until the view is in a
  window and the window system/messenger exist, `UIScreen.screens` index is range-checked.
