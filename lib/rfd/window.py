# RvtFamilyDowngrade - progress and result windows (WPF, built from XAML text so they work under pyRevit CPython).
# Nothing here changes a Revit document. If WPF cannot be loaded the caller falls back to a plain message box.
import os

_COLORS = {'PASS': ('#E9F4E4', '#2E6B12', '#B9D9A8'),
           'WARNING': ('#FBF0DC', '#7A4A08', '#EBCB8E'),
           'FAIL': ('#FBE9E9', '#8F2020', '#EDB5B5'),
           'NOT CHECKED': ('#EFEFEF', '#444444', '#CFCFCF')}
_TITLE = {'PASS': 'Pass', 'WARNING': 'Warning', 'FAIL': 'Fail', 'NOT CHECKED': 'Not checked'}
STAGES = ['Rebuilding', 'Saving', 'Checking family types', 'Checking connectors', 'Preparing report']

_RESULT_XAML = '''
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="RvtFamilyDowngrade" Width="500" SizeToContent="Height" ResizeMode="NoResize"
        WindowStartupLocation="CenterScreen" Background="#FFFFFF" FontFamily="Segoe UI" FontSize="13"
        ShowInTaskbar="False">
  <StackPanel Margin="22,18,22,18">
    <TextBlock x:Name="Name" FontSize="18" FontWeight="SemiBold" Foreground="#1A1A1A" TextWrapping="Wrap"/>
    <TextBlock x:Name="Versions" Foreground="#666666" Margin="0,2,0,14"/>
    <Border x:Name="Banner" CornerRadius="6" BorderThickness="1" Padding="14,10,14,11" Margin="0,0,0,14">
      <StackPanel>
        <TextBlock x:Name="Result" FontSize="16" FontWeight="SemiBold"/>
        <TextBlock x:Name="Wording" Margin="0,2,0,0" TextWrapping="Wrap"/>
      </StackPanel>
    </Border>
    <UniformGrid Columns="2" Margin="-4,0,-4,10">
      <Border Background="#F4F4F2" CornerRadius="6" Margin="4" Padding="12,8">
        <StackPanel><TextBlock Text="Family types tested" Foreground="#666666" FontSize="12"/>
          <TextBlock x:Name="Types" FontSize="18" FontWeight="SemiBold" Foreground="#1A1A1A"/></StackPanel>
      </Border>
      <Border Background="#F4F4F2" CornerRadius="6" Margin="4" Padding="12,8">
        <StackPanel><TextBlock Text="Connectors verified" Foreground="#666666" FontSize="12"/>
          <TextBlock x:Name="Conns" FontSize="18" FontWeight="SemiBold" Foreground="#1A1A1A"/></StackPanel>
      </Border>
      <Border Background="#F4F4F2" CornerRadius="6" Margin="4" Padding="12,8">
        <StackPanel><TextBlock Text="Critical differences" Foreground="#666666" FontSize="12"/>
          <TextBlock x:Name="Critical" FontSize="18" FontWeight="SemiBold" Foreground="#1A1A1A"/></StackPanel>
      </Border>
      <Border Background="#F4F4F2" CornerRadius="6" Margin="4" Padding="12,8">
        <StackPanel><TextBlock x:Name="ReviewLabel" Text="Review items" Foreground="#666666" FontSize="12"/>
          <TextBlock x:Name="Review" FontSize="18" FontWeight="SemiBold" Foreground="#1A1A1A"/></StackPanel>
      </Border>
    </UniformGrid>
    <TextBlock x:Name="ItemsTitle" Text="What to check" FontWeight="SemiBold" Foreground="#1A1A1A" Margin="0,4,0,4"/>
    <StackPanel x:Name="Items"/>
    <TextBlock x:Name="More" Foreground="#666666" Margin="0,6,0,0" TextWrapping="Wrap"/>
    <Button x:Name="Open" Content="Open rebuilt family" Height="36" Margin="0,16,0,0" Background="#1F1F1F" Foreground="#FFFFFF"
            BorderThickness="0" FontWeight="SemiBold"/>
    <UniformGrid Columns="2" Margin="-4,8,-4,0">
      <Button x:Name="Diff" Content="View differences" Height="34" Margin="4,0" Background="#FFFFFF" BorderBrush="#BDBDBD"/>
      <Button x:Name="Save" Content="Save report" Height="34" Margin="4,0" Background="#FFFFFF" BorderBrush="#BDBDBD"/>
    </UniformGrid>
    <TextBlock x:Name="Note" Foreground="#666666" FontSize="12" Margin="0,8,0,0" TextWrapping="Wrap"/>
    <TextBlock x:Name="Never" Foreground="#8A8A8A" FontSize="11.5" Margin="0,10,0,0" TextWrapping="Wrap"/>
  </StackPanel>
</Window>
'''

_LIST_XAML = '''
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="RvtFamilyDowngrade - differences" Width="620" Height="560" MinWidth="420" MinHeight="300"
        WindowStartupLocation="CenterScreen" Background="#FFFFFF" FontFamily="Segoe UI" FontSize="13" ShowInTaskbar="False">
  <DockPanel Margin="20,16,20,16">
    <TextBlock x:Name="Head" DockPanel.Dock="Top" FontSize="16" FontWeight="SemiBold" Foreground="#1A1A1A" TextWrapping="Wrap"/>
    <TextBlock x:Name="Sub" DockPanel.Dock="Top" Foreground="#666666" Margin="0,2,0,10" TextWrapping="Wrap"/>
    <Button x:Name="Close" DockPanel.Dock="Bottom" Content="Close" Height="32" Width="110" HorizontalAlignment="Right" Margin="0,12,0,0"
            Background="#FFFFFF" BorderBrush="#BDBDBD"/>
    <ScrollViewer VerticalScrollBarVisibility="Auto"><StackPanel x:Name="Items"/></ScrollViewer>
  </DockPanel>
</Window>
'''

_PROGRESS_XAML = '''
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="RvtFamilyDowngrade" Width="400" SizeToContent="Height" ResizeMode="NoResize" WindowStyle="ToolWindow"
        WindowStartupLocation="CenterScreen" Background="#FFFFFF" FontFamily="Segoe UI" FontSize="13" ShowInTaskbar="False" Topmost="True">
  <StackPanel Margin="22,18,22,18">
    <TextBlock x:Name="Name" FontSize="16" FontWeight="SemiBold" Foreground="#1A1A1A" TextWrapping="Wrap"/>
    <TextBlock x:Name="Detail" Foreground="#666666" Margin="0,2,0,12" TextWrapping="Wrap"/>
    <StackPanel x:Name="Stages"/>
  </StackPanel>
</Window>
'''


def _wpf():
    import clr
    for a in ('PresentationFramework', 'PresentationCore', 'WindowsBase', 'System.Xaml'):
        clr.AddReference(a)
    import System
    import System.Windows as W
    from System.Windows.Markup import XamlReader
    return System, W, XamlReader


def _brush(W, hexcolor):
    from System.Windows.Media import BrushConverter
    return BrushConverter().ConvertFromString(hexcolor)


def _own(W, win, hwnd):
    if hwnd:
        try:
            from System.Windows.Interop import WindowInteropHelper
            WindowInteropHelper(win).Owner = hwnd
            win.WindowStartupLocation = W.WindowStartupLocation.CenterOwner
        except Exception:
            pass


def _item_block(W, item, show_family):
    """One difference: a coloured tag, what it is, and what to do about it."""
    from System.Windows.Controls import StackPanel, TextBlock, Border
    bg, fg, bd = _COLORS.get(item['severity'], _COLORS['NOT CHECKED'])
    outer = Border()
    outer.BorderBrush = _brush(W, '#E4E4E4')
    outer.BorderThickness = W.Thickness(0, 0, 0, 1)
    outer.Padding = W.Thickness(0, 7, 0, 8)
    sp = StackPanel()
    tag = Border()
    tag.Background = _brush(W, bg)
    tag.CornerRadius = W.CornerRadius(3)
    tag.Padding = W.Thickness(6, 1, 6, 2)
    tag.HorizontalAlignment = W.HorizontalAlignment.Left
    tt = TextBlock()
    tt.Text = _TITLE.get(item['severity'], item['severity']) + ((' - ' + item['family']) if show_family else '')
    tt.Foreground = _brush(W, fg)
    tt.FontSize = 11.5
    tag.Child = tt
    sp.Children.Add(tag)
    what = TextBlock()
    what.Text = item['what']
    what.TextWrapping = W.TextWrapping.Wrap
    what.Foreground = _brush(W, '#1A1A1A')
    what.Margin = W.Thickness(0, 4, 0, 0)
    sp.Children.Add(what)
    if item.get('action'):
        act = TextBlock()
        act.Text = 'What to do: ' + item['action']
        act.TextWrapping = W.TextWrapping.Wrap
        act.Foreground = _brush(W, '#666666')
        act.FontSize = 12
        act.Margin = W.Thickness(0, 2, 0, 0)
        sp.Children.Add(act)
    outer.Child = sp
    return outer


def build_result(data, max_items=3):
    """The result window, not yet shown. Returns (window, parts) where parts holds the named controls."""
    System, W, XamlReader = _wpf()
    win = XamlReader.Parse(_RESULT_XAML)
    g = lambda n: win.FindName(n)
    res = data['result']
    bg, fg, bd = _COLORS[res]
    g('Name').Text = data.get('name') or 'Family'
    g('Versions').Text = 'Revit %s to Revit %s' % (data.get('source') or '?', data.get('target') or '?')
    g('Banner').Background = _brush(W, bg)
    g('Banner').BorderBrush = _brush(W, bd)
    g('Result').Text = _TITLE[res]
    g('Result').Foreground = _brush(W, fg)
    g('Wording').Text = data['wording']
    g('Wording').Foreground = _brush(W, fg)
    g('Types').Text = '%d of %d' % tuple(data['types'])
    g('Conns').Text = ('%d of %d' % tuple(data['connectors'])) if data['connectors'][1] else 'None in family'
    g('Critical').Text = str(data['critical'])
    if data['not_checked']:
        g('ReviewLabel').Text = 'Review items / not checked'
        g('Review').Text = '%d / %d' % (data['review'], data['not_checked'])
    else:
        g('Review').Text = str(data['review'])
    items = data['items']
    if not items:
        g('ItemsTitle').Text = 'Nothing to review'
    for it in items[:max_items]:
        g('Items').Children.Add(_item_block(W, it, data.get('multi')))
    if len(items) > max_items:
        g('More').Text = '%d more in "View differences".' % (len(items) - max_items)
    else:
        g('More').Visibility = W.Visibility.Collapsed
    g('Never').Text = 'Not checked by this version: ' + '; '.join(data.get('never_checked') or []) + '.'
    if not data.get('master') or not os.path.exists(data['master']):
        g('Open').IsEnabled = False
        g('Open').Content = 'Rebuilt family not saved'
    if not items:
        g('Diff').IsEnabled = False
    g('Note').Visibility = W.Visibility.Collapsed
    return win, g


def build_list(data):
    System, W, XamlReader = _wpf()
    win = XamlReader.Parse(_LIST_XAML)
    g = lambda n: win.FindName(n)
    g('Head').Text = '%s - %s' % (data.get('name') or 'Family', _TITLE[data['result']])
    g('Sub').Text = '%d critical, %d not checked, %d to review. Critical first.' % (data['critical'], data['not_checked'], data['review'])
    for it in data['items']:
        g('Items').Children.Add(_item_block(W, it, data.get('multi')))
    return win, g


def show_result(data, hwnd=None):
    """Show the result. Returns 'open' when the user asked for the rebuilt family, otherwise None.
    The caller opens the family: a Revit document may only be opened after this window has closed."""
    System, W, XamlReader = _wpf()
    win, g = build_result(data)
    _own(W, win, hwnd)
    state = {'action': None}

    def on_open(s, e):
        state['action'] = 'open'
        win.Close()

    def on_diff(s, e):
        lw, lg = build_list(data)
        lw.Owner = win
        lg('Close').Click += lambda s2, e2: lw.Close()
        lw.ShowDialog()

    def on_save(s, e):
        note = g('Note')
        note.Visibility = W.Visibility.Visible
        try:
            src = data.get('report_path')
            if not src or not os.path.exists(src):
                note.Text = 'No report file was written for this rebuild.'
                return
            from Microsoft.Win32 import SaveFileDialog
            dlg = SaveFileDialog()
            dlg.Title = 'Save the full report'
            dlg.Filter = 'Text file (*.txt)|*.txt'
            dlg.FileName = '%s - downgrade report.txt' % (data.get('name') or 'Family')
            dlg.InitialDirectory = os.path.dirname(src)
            dlg.OverwritePrompt = True
            if dlg.ShowDialog(win):
                with open(src, encoding='utf-8') as fh:
                    text = fh.read()
                with open(str(dlg.FileName), 'w', encoding='utf-8') as fh:
                    fh.write(text)
                note.Text = 'Report saved: %s' % dlg.FileName
            else:
                note.Text = 'A copy is already next to the rebuilt family: %s' % src
        except Exception as ex:
            note.Text = 'The report could not be saved: %s' % str(ex).split('\n')[0]

    g('Open').Click += on_open
    g('Diff').Click += on_diff
    g('Save').Click += on_save
    win.ShowDialog()
    return state['action']


class Progress(object):
    """A small window that lists the stages and ticks them off. Revit works on the same thread, so the
    window is repainted each time a stage is reported."""

    def __init__(self, title, hwnd=None):
        self.ok = False
        try:
            System, W, XamlReader = _wpf()
            self.System, self.W = System, W
            self.win = XamlReader.Parse(_PROGRESS_XAML)
            self.win.FindName('Name').Text = title
            self.detail = self.win.FindName('Detail')
            from System.Windows.Controls import TextBlock
            self.rows = []
            for s in STAGES:
                tb = TextBlock()
                tb.Text = u'\u2022  ' + s
                tb.Foreground = _brush(W, '#9A9A9A')
                tb.Margin = W.Thickness(0, 3, 0, 3)
                self.win.FindName('Stages').Children.Add(tb)
                self.rows.append(tb)
            _own(W, self.win, hwnd)
            self.win.Show()
            self.at = -1
            self.ok = True
            self._pump()
        except Exception:
            self.ok = False

    def _pump(self):
        try:
            from System.Windows.Threading import Dispatcher, DispatcherPriority, DispatcherFrame
            frame = DispatcherFrame()

            def stop():
                frame.Continue = False
            Dispatcher.CurrentDispatcher.BeginInvoke(DispatcherPriority.Background, self.System.Action(stop))
            Dispatcher.PushFrame(frame)
        except Exception:
            pass

    def stage(self, text):
        """text is what rebuild_package reports: 'Rebuilding X', 'Saving X', 'Checking X', 'Preparing report'."""
        if not self.ok:
            return
        try:
            t = (text or '').lower()
            if t.startswith('rebuilding'):
                idx = [0]
            elif t.startswith('saving'):
                idx = [1]
            elif t.startswith('checking'):
                idx = [2, 3]
            elif t.startswith('preparing'):
                idx = [4]
            else:
                idx = []
            self.detail.Text = text or ''
            if idx:
                for k, tb in enumerate(self.rows):
                    name = STAGES[k]
                    if k < idx[0]:
                        tb.Text = u'\u2713  ' + name
                        tb.Foreground = _brush(self.W, '#2E6B12')
                    elif k in idx:
                        tb.Text = u'\u25B8  ' + name
                        tb.Foreground = _brush(self.W, '#1A1A1A')
                    else:
                        tb.Text = u'\u2022  ' + name
                        tb.Foreground = _brush(self.W, '#9A9A9A')
                self.at = idx[-1]
            self._pump()
        except Exception:
            pass

    def close(self):
        if not self.ok:
            return
        try:
            self.win.Close()
        except Exception:
            pass
        self.ok = False


def render_png(win, path, width=500):
    """Draw a window that is not shown into a PNG file (used to check the layout without blocking Revit)."""
    System, W, XamlReader = _wpf()
    from System.Windows.Media.Imaging import RenderTargetBitmap, PngBitmapEncoder, BitmapFrame
    from System.Windows.Media import PixelFormats
    from System.IO import FileStream, FileMode
    root = win.Content
    win.Content = None
    try:
        root.Measure(W.Size(width, 10000.0))
        h = root.DesiredSize.Height
        root.Arrange(W.Rect(0, 0, width, h))
        root.UpdateLayout()
        bmp = RenderTargetBitmap(int(width * 2), int(h * 2) + 2, 192.0, 192.0, PixelFormats.Pbgra32)
        from System.Windows.Media import DrawingVisual, VisualBrush
        dv = DrawingVisual()
        dc = dv.RenderOpen()
        dc.DrawRectangle(_brush(W, '#FFFFFF'), None, W.Rect(0, 0, width, h))
        dc.DrawRectangle(VisualBrush(root), None, W.Rect(0, 0, width, h))
        dc.Close()
        bmp.Render(dv)
        enc = PngBitmapEncoder()
        enc.Frames.Add(BitmapFrame.Create(bmp))
        fs = FileStream(path, FileMode.Create)
        try:
            enc.Save(fs)
        finally:
            fs.Close()
    finally:
        win.Content = root
    return path
