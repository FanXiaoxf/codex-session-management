// Declarations for cross-compiling without Apple's SDK. When the SDK is
// available, Puppy.m imports the platform headers instead.
#include <objc/NSObject.h>
typedef struct { double x, y; } NSPoint;
typedef struct { double width, height; } NSSize;
typedef struct { NSPoint origin; NSSize size; } NSRect;
typedef NSUInteger NSWindowStyleMask;
enum { NSWindowStyleMaskNonactivatingPanel=128, NSBackingStoreBuffered=2,
       NSFloatingWindowLevel=3, NSWindowCollectionBehaviorCanJoinAllSpaces=1,
       NSWindowCollectionBehaviorFullScreenAuxiliary=256, NSApplicationActivationPolicyAccessory=1,
       NSViewWidthSizable=2, NSViewHeightSizable=16, NSEventTypeLeftMouseDown=1,
       NSEventTypeMouseMoved=5, NSUTF8StringEncoding=4, NSTrackingMouseEnteredAndExited=1, NSTrackingMouseMoved=2,
       NSTrackingActiveAlways=128, NSTrackingInVisibleRect=512 };
@class NSError, NSNotification, NSData, NSArray, NSMenu, NSMenuItem, NSURL, NSColor, NSImage;
@protocol NSApplicationDelegate @end
@protocol WKScriptMessageHandler @end
@protocol WKNavigationDelegate @end
@interface NSString : NSObject
+ (instancetype)stringWithFormat:(NSString *)fmt, ...;
- (instancetype)initWithBytes:(const void *)data length:(NSUInteger)n encoding:(NSUInteger)e;
- (NSString *)stringByAppendingPathComponent:(NSString *)component;
- (NSString *)stringByAppendingString:(NSString *)other;
- (BOOL)isEqualToString:(NSString *)other;
- (NSData *)dataUsingEncoding:(NSUInteger)e;
@property (readonly) NSUInteger length;
@end
@interface NSData : NSObject
- (NSString *)base64EncodedStringWithOptions:(NSUInteger)options;
@end
extern SEL NSSelectorFromString(NSString *name);
@interface NSNumber : NSObject
+ (NSNumber *)numberWithBool:(BOOL)value;
@property (readonly) BOOL boolValue;
@end
@interface NSArray : NSObject
+ (instancetype)arrayWithObjects:(const id [])objects count:(NSUInteger)count;
- (BOOL)containsObject:(id)object;
@end
@interface NSDictionary : NSObject
- (id)objectForKeyedSubscript:(id)key;
@end
@interface NSMutableDictionary : NSDictionary
- (void)setObject:(id)value forKeyedSubscript:(id)key;
- (void)removeObjectForKey:(id)key;
@end
@interface NSURL : NSObject
+ (instancetype)fileURLWithPath:(NSString *)path;
- (BOOL)isFileURL;
@property (readonly) NSURL *URLByResolvingSymlinksInPath;
@property (readonly) NSString *path;
@end
@interface NSURLRequest : NSObject
@property (readonly) NSURL *URL;
@end
@interface NSBundle : NSObject
@property (class, readonly) NSBundle *mainBundle;
@property (readonly) NSString *bundlePath, *resourcePath;
@end
@interface NSUserDefaults : NSObject
@property (class, readonly) NSUserDefaults *standardUserDefaults;
- (NSString *)stringForKey:(NSString *)key;
- (void)setObject:(id)object forKey:(NSString *)key;
@end
@interface NSProcessInfo : NSObject
@property (class, readonly) NSProcessInfo *processInfo;
@property (readonly) NSDictionary *environment;
@end
@interface NSFileHandle : NSObject
@property (readonly) int fileDescriptor;
- (BOOL)writeData:(NSData *)data error:(NSError **)error;
- (BOOL)closeAndReturnError:(NSError **)error;
@end
@interface NSPipe : NSObject
@property (readonly) NSFileHandle *fileHandleForReading, *fileHandleForWriting;
@end
@interface NSTask : NSObject
@property (copy) NSURL *executableURL, *currentDirectoryURL;
@property (copy) NSArray *arguments;
@property (copy) NSDictionary *environment;
@property (strong) id standardInput, standardOutput;
- (BOOL)launchAndReturnError:(NSError **)error;
@end
@interface NSJSONSerialization : NSObject
+ (NSData *)dataWithJSONObject:(id)object options:(NSUInteger)opts error:(NSError **)error;
@end
@interface NSApplication : NSObject
@property (class, readonly) NSApplication *sharedApplication;
@property (weak) id delegate;
- (BOOL)setActivationPolicy:(NSInteger)policy;
- (void)run;
- (void)terminate:(id)sender;
@end
@interface NSMenu : NSObject
- (NSMenuItem *)addItemWithTitle:(NSString *)title action:(SEL)action keyEquivalent:(NSString *)key;
@end
@interface NSMenuItem : NSObject
@property (weak) id target;
@end
@interface NSStatusBar : NSObject
@property (class, readonly) NSStatusBar *systemStatusBar;
- (id)statusItemWithLength:(double)length;
@end
@interface NSStatusBarButton : NSObject
@property (strong) NSImage *image;
@property (copy) NSString *toolTip;
@end
@interface NSStatusItem : NSObject
@property (readonly) NSStatusBarButton *button;
@property (strong) NSMenu *menu;
@end
@interface NSImage : NSObject
- (instancetype)initWithContentsOfFile:(NSString *)path;
@property NSSize size;
@end
@interface NSScreen : NSObject
@property (class, readonly) NSScreen *mainScreen;
@property (readonly) NSRect visibleFrame;
@end
@interface NSColor : NSObject
@property (class, readonly) NSColor *clearColor, *blackColor;
@property (readonly) struct CGColor *CGColor;
@end
@interface NSEvent : NSObject
@property (readonly) NSUInteger type;
@property (readonly) double timestamp;
@property (readonly) NSPoint locationInWindow;
@end
@interface CALayer : NSObject
+ (instancetype)layer;
- (void)addSublayer:(CALayer *)layer;
@property (strong) CALayer *mask;
@property struct CGColor *backgroundColor;
@property NSRect frame;
@property double cornerRadius;
@property BOOL hidden;
@end
@interface CATransaction : NSObject
+ (void)begin;
+ (void)setDisableActions:(BOOL)disable;
+ (void)commit;
@end
@interface CAMediaTimingFunction : NSObject
+ (instancetype)functionWithControlPoints:(float)x1 :(float)y1 :(float)x2 :(float)y2;
@end
@interface NSAnimationContext : NSObject
+ (void)runAnimationGroup:(void (^)(NSAnimationContext *))changes completionHandler:(void (^)(void))completion;
@property double duration;
@property (strong) CAMediaTimingFunction *timingFunction;
@end
@interface NSTrackingArea : NSObject
- (instancetype)initWithRect:(NSRect)rect options:(NSUInteger)options owner:(id)owner userInfo:(NSDictionary *)info;
@end
@interface NSView : NSObject
@property NSUInteger autoresizingMask;
@property BOOL wantsLayer, needsLayout;
@property (readonly) NSRect bounds;
@property (strong) CALayer *layer;
- (void)layout;
- (void)addTrackingArea:(NSTrackingArea *)area;
- (void)setValue:(id)value forKey:(NSString *)key;
@end
@interface NSPanel : NSObject
- (instancetype)initWithContentRect:(NSRect)r styleMask:(NSWindowStyleMask)style
                           backing:(NSUInteger)b defer:(BOOL)d;
@property BOOL floatingPanel, acceptsMouseMovedEvents, hidesOnDeactivate, releasedWhenClosed, opaque, hasShadow;
@property NSInteger level;
@property NSUInteger collectionBehavior;
@property (copy) NSString *title;
@property (strong) NSColor *backgroundColor;
@property (strong) NSView *contentView;
@property (readonly) NSScreen *screen;
@property (readonly) NSRect frame;
@property (readonly) BOOL isVisible;
- (instancetype)animator;
- (void)setFrame:(NSRect)frame display:(BOOL)display;
- (void)orderFrontRegardless;
- (void)makeKeyAndOrderFront:(id)sender;
- (void)orderOut:(id)sender;
- (void)performWindowDragWithEvent:(NSEvent *)event;
- (void)sendEvent:(NSEvent *)event;
- (BOOL)setFrameAutosaveName:(NSString *)name;
- (BOOL)setFrameUsingName:(NSString *)name force:(BOOL)force;
@end
@interface WKUserContentController : NSObject
- (void)addScriptMessageHandler:(id)handler name:(NSString *)name;
@end
@interface WKScriptMessage : NSObject
@property (readonly) id body;
@end
typedef NSInteger WKNavigationActionPolicy;
enum { WKNavigationActionPolicyCancel=0, WKNavigationActionPolicyAllow=1 };
@interface WKNavigationAction : NSObject
@property (readonly) NSURLRequest *request;
@end
@interface WKWebViewConfiguration : NSObject
@property (readonly) WKUserContentController *userContentController;
@end
@interface WKWebView : NSView
@property (copy) NSColor *underPageBackgroundColor;
@property (weak) id navigationDelegate;
- (instancetype)initWithFrame:(NSRect)rect configuration:(WKWebViewConfiguration *)configuration;
- (id)loadFileURL:(NSURL *)file allowingReadAccessToURL:(NSURL *)root;
- (void)evaluateJavaScript:(NSString *)script completionHandler:(void (^)(id, NSError *))block;
@end
