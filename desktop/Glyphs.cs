using System;
using System.Collections.Generic;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Animation;

// Original 24-unit paths. Each icon is a single WPF visual, including the
// five independently animated bars of the Puppy mark.
static class Glyphs
{
    public static FrameworkElement Icon(string name, double size, string hex, bool animate = false)
    {
        var color = (Color)ColorConverter.ConvertFromString(hex);
        return new Symbol(name, size, color, animate && SystemParameters.ClientAreaAnimation);
    }

    private static readonly Dictionary<string, Geometry> Paths = new Dictionary<string, Geometry>();

    internal static Geometry Path(string data)
    {
        lock (Paths)
        {
            Geometry shape;
            if (!Paths.TryGetValue(data, out shape))
            {
                shape = Geometry.Parse(data);
                shape.Freeze();
                Paths.Add(data, shape);
            }
            return shape;
        }
    }

    private sealed class Symbol : FrameworkElement
    {
        private readonly DrawingGroup art = new DrawingGroup();
        private readonly RotateTransform spin;
        private readonly RectangleGeometry[] bars;
        private static readonly double[] Heights = { 7.2, 14.1, 20.8, 15.2, 8.2 };

        internal Symbol(string name, double size, Color color, bool animate)
        {
            Width = Height = size;
            IsHitTestVisible = false;
            Focusable = false;
            var ink = new SolidColorBrush(color);
            ink.Freeze();
            var pen = new Pen(ink, 1.9)
            {
                StartLineCap = PenLineCap.Round,
                EndLineCap = PenLineCap.Round,
                LineJoin = PenLineJoin.Round
            };
            pen.Freeze();
            using (var dc = art.Open())
            {
                if (name == "wave")
                {
                    if (animate) bars = new RectangleGeometry[Heights.Length];
                    for (int i = 0; i < Heights.Length; i++)
                    {
                        var bar = new RectangleGeometry(Bar(i, Heights[i]), 1.33, 1.33);
                        if (animate) bars[i] = bar;
                        dc.DrawGeometry(ink, null, bar);
                    }
                }
                else if (name == "running")
                {
                    dc.PushOpacity(.19);
                    Ring(dc, pen);
                    dc.Pop();
                    dc.DrawGeometry(null, pen, Path("M12,2.8 A9.2,9.2 0 1 1 2.8,12"));
                }
                else
                {
                    DrawMark(dc, name, ink, pen);
                }
            }
            if (animate && name == "running")
            {
                spin = new RotateTransform(0, 12, 12);
                art.Transform = spin;
            }
            if (bars != null || spin != null)
                IsVisibleChanged += VisibilityChanged;
            else
                art.Freeze();
        }

        private static Rect Bar(int index, double height)
        {
            return new Rect(12 + (index - 2) * 4.45 - 1.33, 12 - height / 2, 2.66, height);
        }

        // Release animation clocks when a panel is folded or removed.
        private void VisibilityChanged(object sender, DependencyPropertyChangedEventArgs e)
        {
            if (spin != null)
            {
                spin.BeginAnimation(RotateTransform.AngleProperty, IsVisible
                    ? new DoubleAnimation(0, 360, TimeSpan.FromMilliseconds(1050))
                        { RepeatBehavior = RepeatBehavior.Forever }
                    : null);
            }
            if (bars == null) return;
            for (int i = 0; i < bars.Length; i++)
            {
                RectAnimation breath = null;
                if (IsVisible)
                {
                    breath = new RectAnimation
                    {
                        From = Bar(i, Heights[i]),
                        To = Bar(i, Heights[i] * .72),
                        BeginTime = TimeSpan.FromMilliseconds(i * 125),
                        Duration = TimeSpan.FromMilliseconds(850),
                        EasingFunction = new SineEase { EasingMode = EasingMode.EaseInOut },
                        AutoReverse = true,
                        RepeatBehavior = RepeatBehavior.Forever
                    };
                }
                bars[i].BeginAnimation(RectangleGeometry.RectProperty, breath);
            }
        }

        protected override void OnRender(DrawingContext dc)
        {
            double scale = Math.Min(RenderSize.Width, RenderSize.Height) / 24;
            dc.PushTransform(new MatrixTransform(scale, 0, 0, scale,
                RenderSize.Width / 2 - 12 * scale, RenderSize.Height / 2 - 12 * scale));
            dc.DrawDrawing(art);
            dc.Pop();
        }

        private static void Ring(DrawingContext dc, Pen pen)
        {
            dc.DrawEllipse(null, pen, new Point(12, 12), 9.2, 9.2);
        }

        private static void Dot(DrawingContext dc, Brush brush, double x, double y)
        {
            dc.DrawEllipse(brush, null, new Point(x, y), 1.18, 1.18);
        }

        private static void DrawMark(DrawingContext dc, string name, Brush ink, Pen pen)
        {
            string outline;
            switch (name)
            {
                case "tray":
                    outline = "M12,3 V13 M7.5,8.5 L12,13 16.5,8.5 M3,13 V18 Q3,20 5,20 H19 Q21,20 21,18 V13";
                    break;
                case "window":
                    dc.DrawRoundedRectangle(null,pen,new Rect(2.5,4,19,16),3,3);
                    outline = "M3,9 H21 M14,15.5 H17.5";
                    break;
                case "folder":
                    outline = "M2.6,7.1 Q2.6,4.5 5.2,4.5 H9 Q10.1,4.5 10.9,5.4 L12.6,7 H18.9 " +
                        "Q21.4,7 21.4,9.5 V17.2 Q21.4,19.8 18.8,19.8 H5.2 Q2.6,19.8 2.6,17.2 Z M2.9,9.7 H21";
                    break;
                case "up":
                    outline = "M5.5,11.3 L12,5.5 18.5,11.3 M5.5,18.5 L12,12.7 18.5,18.5";
                    break;
                case "down":
                    outline = "M5.2,9 L12,15.5 18.8,9";
                    break;
                case "right":
                    outline = "M9,5.2 L15.5,12 9,18.8";
                    break;
                case "left":
                    outline = "M15,5.2 L8.5,12 15,18.8";
                    break;
                case "refresh":
                    outline = "M20.3,9.2 C18.8,5.1 15.4,3 11.8,3.2 A8.8,8.8 0 1 0 20.5,14.4 " +
                        "M20.5,3.8 V9.4 H14.9";
                    break;
                case "eye":
                    dc.DrawEllipse(null, pen, new Point(12, 12), 3, 3);
                    outline = "M1.9,12 Q5.8,4.9 12,4.9 Q18.2,4.9 22.1,12 Q18.2,19.1 12,19.1 Q5.8,19.1 1.9,12 Z";
                    break;
                case "hidden":
                    outline = "M3.1,3.1 L20.9,20.9 M9.4,5.3 Q10.6,4.9 12,4.9 Q18.2,4.9 22.1,12 Q21,14.1 19.4,15.5 " +
                        "M16.5,18 Q14.4,19.1 12,19.1 Q5.8,19.1 1.9,12 Q3.8,8.6 6.6,6.6 " +
                        "M9.9,9.9 A3,3 0 0 0 14.1,14.1";
                    break;
                case "more":
                    for (int x = 5; x <= 19; x += 7)
                        dc.DrawEllipse(ink, null, new Point(x, 12), 1.65, 1.65);
                    return;
                case "moon":
                    outline = "M20.9,14.7 A9.2,9.2 0 1 1 9.3,3.1 A8.7,8.7 0 0 0 20.9,14.7 Z";
                    break;
                case "sun":
                    dc.DrawEllipse(null, pen, new Point(12, 12), 4.7, 4.7);
                    outline = "M12,1.8 V4 M12,20 V22.2 M1.8,12 H4 M20,12 H22.2 " +
                        "M4.8,4.8 L6.3,6.3 M17.7,17.7 L19.2,19.2 M4.8,19.2 L6.3,17.7 M17.7,6.3 L19.2,4.8";
                    break;
                case "check":
                    outline = "M4.1,12.6 L9.4,17.8 20.1,6.5";
                    break;
                case "done":
                    Ring(dc, pen);
                    outline = "M7.7,12.2 L10.6,15.1 16.5,9";
                    break;
                case "stop":
                    Ring(dc, pen);
                    dc.DrawRoundedRectangle(ink, null, new Rect(8.3, 8.3, 7.4, 7.4), 1.55, 1.55);
                    return;
                case "shield":
                    outline = "M12,2.3 Q15.6,4.5 20.2,5.4 V10 C20.2,15.5 17.4,19.2 12,21.8 " +
                        "C6.6,19.2 3.8,15.5 3.8,10 V5.4 Q8.4,4.5 12,2.3 Z M8.5,11.6 L11,14.1 15.9,9.1";
                    break;
                case "question":
                    Dot(dc, ink, 12, 15.15);
                    outline = "M12,3.1 C6.4,3.1 2.4,6.6 2.4,11.3 Q2.4,15.2 5.7,17.4 L4.8,21 " +
                        "Q7.4,20.7 9.6,19.2 Q10.7,19.5 12,19.5 C17.6,19.5 21.6,16.1 21.6,11.3 " +
                        "C21.6,6.6 17.6,3.1 12,3.1 Z M9.8,8.9 C10.3,6.4 14.5,6.6 14.4,9.1 " +
                        "C14.4,10.8 12,10.8 12,12.3";
                    break;
                case "error":
                    Ring(dc, pen);
                    Dot(dc, ink, 12, 16.05);
                    outline = "M12,7.6 V12.8";
                    break;
                case "bell":
                    outline = "M12,3.9 C8.1,3.9 5.8,6.5 5.8,10 Q5.8,13.4 3.8,15.9 Q2.8,17.5 5.2,17.5 " +
                        "H18.8 Q21.2,17.5 20.2,15.9 Q18.2,13.4 18.2,10 C18.2,6.5 15.9,3.9 12,3.9 Z " +
                        "M12,2.2 V3.7 M9.6,20.1 Q12,22.9 14.4,20.1";
                    break;
                case "close":
                    outline = "M5.9,5.9 L18.1,18.1 M18.1,5.9 L5.9,18.1";
                    break;
                case "search":
                    dc.DrawEllipse(null, pen, new Point(10.6, 10.6), 7.35, 7.35);
                    outline = "M15.9,15.9 L21,21";
                    break;
                case "quit":
                    outline = "M12,2.4 V11.7 M7.4,5.2 A8.7,8.7 0 1 0 16.6,5.2";
                    break;
                case "keyboard":
                    dc.DrawRoundedRectangle(null,pen,new Rect(1.8,5,20.4,14),3,3);
                    outline="M6,9 h.2 M10,9 h.2 M14,9 h.2 M18,9 h.2 M6,12 h.2 M10,12 h.2 M14,12 h.2 M18,12 h.2 M8,15 H16";
                    break;
                case "startup":
                    outline="M7,13 L12,8 17,13 M12,9 V21 M3,11 V6 Q3,3 6,3 H18 Q21,3 21,6 V11";
                    break;
                case "adjust":
                    dc.DrawEllipse(null,pen,new Point(8,7),2.7,2.7);
                    dc.DrawEllipse(null,pen,new Point(16,17),2.7,2.7);
                    outline="M3,7 H5 M11,7 H21 M3,17 H13 M19,17 H21";
                    break;
                case "beaker":
                    outline = "M8.1,3 H15.9 M9.5,3 V9.5 L3.9,18.3 Q2.4,21 5.9,21 H18.1 " +
                        "Q21.6,21 20.1,18.3 L14.5,9.5 V3 M6.8,14 C10.7,12 13.5,16.2 17.2,14";
                    break;
                case "info":
                    Ring(dc, pen);
                    Dot(dc, ink, 12, 7.95);
                    outline = "M10.8,11.3 H12.1 V16.3 H13.5";
                    break;
                case "pin":
                    outline = "M13.8,2.6 L21.4,10.2 M14.8,3.6 L9.2,8.1 Q6.1,7.3 3.8,9.6 " +
                        "L14.4,20.2 Q16.7,17.9 15.9,14.8 L20.4,9.2 M9.1,14.9 L2.8,21.2";
                    break;
                case "motion":
                    dc.DrawEllipse(null, pen, new Point(15.35, 12), 6.1, 6.1);
                    outline = "M2,12 H6 M4,7.5 H7.2 M4,16.5 H7.2";
                    break;
                default:
                    throw new ArgumentException("Unknown glyph " + name, "name");
            }
            dc.DrawGeometry(null, pen, Path(outline));
        }
    }
}
