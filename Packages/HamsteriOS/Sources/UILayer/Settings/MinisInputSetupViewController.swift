import AVFoundation
import Speech
import UIKit

/// Containing-app setup only. No recording, recognition request or model loading
/// happens on keyboard appearance. Permission prompts require this explicit tap.
final class MinisInputSetupViewController: UITableViewController {
  private var authorizing = false
  private let detail = "只需首次在此授权。日常语音按钮不跳回主应用；当前候选只使用本机中文语音模型，不上传录音。iOS 15.5 键盘内采音和准确度尚待验证。"

  init() { super.init(style: .insetGrouped) }
  required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }
  override func viewDidLoad() {
    super.viewDidLoad()
    title = "语音与手写"
    tableView.register(UITableViewCell.self, forCellReuseIdentifier: "status")
  }
  override func viewWillAppear(_ animated: Bool) {
    super.viewWillAppear(animated)
    tableView.reloadData()
  }
  override func numberOfSections(in tableView: UITableView) -> Int { 2 }
  override func tableView(_ tableView: UITableView, numberOfRowsInSection section: Int) -> Int {
    section == 0 ? 4 : 1
  }
  override func tableView(_ tableView: UITableView, titleForHeaderInSection section: Int) -> String? {
    section == 0 ? "不跳转语音" : "中文手写"
  }
  override func tableView(_ tableView: UITableView, titleForFooterInSection section: Int) -> String? {
    section == 0 ? detail : "专用中文笔迹引擎已接本地代码，尚未编译或真机验收。首次在键盘内阅读并确认Google SDK说明，再单独下载中文模型（仅Wi-Fi、需完全访问）。笔迹不上传；SDK会发送性能和使用诊断数据。模型保存在各键盘扩展自己的容器，未假定与主应用共享。"
  }
  override func tableView(_ tableView: UITableView, cellForRowAt indexPath: IndexPath) -> UITableViewCell {
    let cell = tableView.dequeueReusableCell(withIdentifier: "status", for: indexPath)
    var content = cell.defaultContentConfiguration()
    cell.accessoryType = .none
    cell.selectionStyle = .none
    if indexPath.section == 1 {
      content.text = "中文笔迹识别"
      content.secondaryText = "本地适配中，未验收"
    } else {
      switch indexPath.row {
      case 0:
        content.text = "麦克风"
        content.secondaryText = AVAudioSession.sharedInstance().recordPermission == .granted ? "已授权" : "未授权"
      case 1:
        content.text = "语音识别"
        content.secondaryText = SFSpeechRecognizer.authorizationStatus() == .authorized ? "已授权" : "未授权"
      case 2:
        content.text = "本机中文模型能力"
        content.secondaryText = SFSpeechRecognizer(locale: Locale(identifier: "zh-CN"))?.supportsOnDeviceRecognition == true
          ? "系统声明支持，实际可用性待验证" : "系统暂未声明支持"
      default:
        content.text = authorizing ? "正在请求授权…" : "授权语音输入"
        content.textProperties.color = .systemBlue
        cell.selectionStyle = .default
      }
    }
    cell.contentConfiguration = content
    return cell
  }
  override func tableView(_ tableView: UITableView, didSelectRowAt indexPath: IndexPath) {
    tableView.deselectRow(at: indexPath, animated: true)
    guard indexPath.section == 0, indexPath.row == 3, !authorizing else { return }
    if AVAudioSession.sharedInstance().recordPermission == .denied
        || SFSpeechRecognizer.authorizationStatus() == .denied {
      let alert = UIAlertController(title: "语音权限已关闭", message: "可以在系统设置中修改，不会在这里开始录音。", preferredStyle: .alert)
      alert.addAction(UIAlertAction(title: "取消", style: .cancel))
      alert.addAction(UIAlertAction(title: "打开设置", style: .default) { _ in
        guard let url = URL(string: UIApplication.openSettingsURLString) else { return }
        UIApplication.shared.open(url)
      })
      present(alert, animated: true)
      return
    }
    authorizing = true
    tableView.reloadData()
    AVAudioSession.sharedInstance().requestRecordPermission { [weak self] granted in
      guard granted else {
        DispatchQueue.main.async { self?.completeAuthorization() }
        return
      }
      SFSpeechRecognizer.requestAuthorization { _ in
        DispatchQueue.main.async { self?.completeAuthorization() }
      }
    }
  }
  private func completeAuthorization() {
    authorizing = false
    tableView.reloadData()
  }
}
